//! Servidor HTTP (axum), equivalente a `oculos_vision/server.py` (aiohttp).
//! Serve a mesma UI estática e expõe /api/connect, /api/disconnect,
//! /api/state e /api/capture (BLE + contagem de pessoas via YOLO11n/ort).

use std::collections::HashMap;
use std::io::Cursor;
use std::sync::Arc;
use std::time::Instant;

use axum::extract::State;
use axum::routing::{get, post};
use axum::{Json, Router};
use base64::Engine;
use image::{ImageEncoder, RgbImage};
use serde::{Deserialize, Serialize};
use sha1::{Digest, Sha1};
use tokio::sync::Mutex;
use tower_http::services::ServeDir;
use tracing::info;

use crate::describe::{people_sentence, summarize};
use crate::draw::annotate;
use crate::glasses::RdbkGlasses;
use crate::people::count_people;
use crate::vision::{self, Detector};

const DEFAULT_CONF: f32 = 0.25;
const DETECTOR_CONF: f32 = 0.05; // limiar baixo no modelo; o filtro "de verdade" é o DEFAULT_CONF acima, como em server.py::State.detector
const HISTORY_MAX: usize = 12;

fn imgsz_for(w: u32, h: u32) -> u32 {
    if w.max(h) <= 320 { 256 } else { 640 }
}

fn jpeg_data_url(img: &RgbImage, quality: u8) -> String {
    let mut buf = Vec::new();
    let mut cursor = Cursor::new(&mut buf);
    let encoder = image::codecs::jpeg::JpegEncoder::new_with_quality(&mut cursor, quality);
    let _ = encoder.write_image(img.as_raw(), img.width(), img.height(), image::ExtendedColorType::Rgb8);
    format!("data:image/jpeg;base64,{}", base64::engine::general_purpose::STANDARD.encode(&buf))
}
#[derive(Default)]
pub struct AppState {
    pub glasses: Mutex<Option<RdbkGlasses>>,
    pub device: Mutex<serde_json::Value>,
    pub last_photo_hash: Mutex<Option<String>>,
    pub detectors: Mutex<HashMap<u32, Detector>>,
    pub history: Mutex<Vec<serde_json::Value>>,
}

pub type SharedState = Arc<AppState>;

#[derive(Deserialize)]
struct ConnectReq {
    address: String,
    #[allow(dead_code)]
    name: Option<String>,
}

#[derive(Serialize)]
struct ConnectResp {
    ok: bool,
    device: serde_json::Value,
}

#[derive(Serialize)]
struct ErrorResp {
    error: String,
}

async fn connect_handler(
    State(state): State<SharedState>,
    Json(req): Json<ConnectReq>,
) -> Result<Json<ConnectResp>, (axum::http::StatusCode, Json<ErrorResp>)> {
    let glasses = RdbkGlasses::connect(&req.address).await.map_err(|e| {
        (
            axum::http::StatusCode::BAD_GATEWAY,
            Json(ErrorResp { error: e.to_string() }),
        )
    })?;
    let battery = glasses.get_battery().await.unwrap_or(-1);
    *state.glasses.lock().await = Some(glasses);
    let device = serde_json::json!({ "address": req.address, "battery": battery, "family": "rdbk" });
    *state.device.lock().await = device.clone();
    Ok(Json(ConnectResp { ok: true, device }))
}

async fn disconnect_handler(State(state): State<SharedState>) -> Json<serde_json::Value> {
    if let Some(g) = state.glasses.lock().await.take() {
        let _ = g.disconnect().await;
    }
    *state.device.lock().await = serde_json::Value::Null;
    Json(serde_json::json!({ "ok": true }))
}

async fn state_handler(State(state): State<SharedState>) -> Json<serde_json::Value> {
    let connected = state.glasses.lock().await.is_some();
    let device = state.device.lock().await.clone();
    let history = state.history.lock().await.clone();
    Json(serde_json::json!({
        "connected": connected,
        "mock": false,
        "device": device,
        "mode": "people",
        "modes": ["people", "board"],
        "history": history,
        "defaults": { "pre": { "denoise": "bilateral" }, "conf": DEFAULT_CONF, "tta": false, "imgsz": 256 },
    }))
}

async fn capture_handler(
    State(state): State<SharedState>,
) -> Result<Json<serde_json::Value>, (axum::http::StatusCode, Json<ErrorResp>)> {
    let t0 = Instant::now();
    let jpeg = {
        let guard = state.glasses.lock().await;
        let Some(glasses) = guard.as_ref() else {
            return Err((
                axum::http::StatusCode::BAD_REQUEST,
                Json(ErrorResp { error: "Conecte os óculos primeiro".into() }),
            ));
        };
        let (jpeg, t) = glasses.capture_thumbnail().await;
        let Some(jpeg) = jpeg else {
            return Err((
                axum::http::StatusCode::GATEWAY_TIMEOUT,
                Json(ErrorResp { error: t.error.unwrap_or_else(|| "captura falhou".into()) }),
            ));
        };
        info!("captura: {} bytes, shutter_ms={:.0}", jpeg.len(), t.shutter_ms);
        jpeg
    };
    let shutter_ms = t0.elapsed().as_secs_f64() * 1e3;

    let hash = format!("{:x}", Sha1::digest(&jpeg));
    let mut last = state.last_photo_hash.lock().await;
    let skip = last.as_deref() == Some(hash.as_str());
    *last = Some(hash);
    drop(last);
    if skip {
        return Ok(Json(serde_json::json!({ "skip": true, "mode": "people", "hint": "Mesma foto de antes — nada mudou." })));
    }

    let img = vision::decode(&jpeg).map_err(|e| {
        (axum::http::StatusCode::BAD_REQUEST, Json(ErrorResp { error: e.to_string() }))
    })?;
    let (w, h) = (img.width(), img.height());
    let sz = imgsz_for(w, h);

    let t_pre0 = Instant::now();
    let mut dets_guard = state.detectors.lock().await;
    let detector = match dets_guard.entry(sz) {
        std::collections::hash_map::Entry::Occupied(e) => e.into_mut(),
        std::collections::hash_map::Entry::Vacant(e) => {
            let d = Detector::new(sz, DETECTOR_CONF, 0.45, "yolo11n").map_err(|e| {
                (axum::http::StatusCode::INTERNAL_SERVER_ERROR, Json(ErrorResp { error: e.to_string() }))
            })?;
            e.insert(d)
        }
    };

    let r = count_people(detector, &img, true, false, DEFAULT_CONF, true).map_err(|e| {
        (axum::http::StatusCode::INTERNAL_SERVER_ERROR, Json(ErrorResp { error: e.to_string() }))
    })?;
    drop(dets_guard);
    let analysis_ms = t_pre0.elapsed().as_secs_f64() * 1e3;

    let sentence = people_sentence(&r.people, w);
    let others: Vec<_> = r.others.into_iter().filter(|d| d.conf >= 0.35).collect();
    let summ = summarize(&others, w, h, 4);
    let others_sentence = if others.is_empty() {
        String::new()
    } else {
        summ.frase.replacen("Vejo", "Também vejo", 1)
    };

    let annotated = annotate(&img, &r.people, &others);
    let original_url = jpeg_data_url(&img, 85);
    let processed_url = jpeg_data_url(&r.processed, 85);
    let annotated_url = jpeg_data_url(&annotated, 85);

    let people_json: Vec<_> = r
        .people
        .iter()
        .map(|p| serde_json::json!({ "box": p.box_xyxy, "conf": (p.conf * 1000.0).round() / 1000.0 }))
        .collect();

    let total_ms = t0.elapsed().as_secs_f64() * 1e3;
    let res = serde_json::json!({
        "id": chrono_like_id(),
        "mode": "people",
        "source": "ble",
        "count": r.people.len(),
        "sentence": sentence,
        "others_sentence": others_sentence,
        "people": people_json,
        "size": [w, h],
        "bytes": jpeg.len(),
        "pre_steps": r.pre_steps,
        "pre_on": true,
        "skip": false,
        "timings": {
            "shutter_ms": shutter_ms,
            "preprocess_ms": 0.0,
            "inference_ms": analysis_ms,
            "analysis_total_ms": total_ms,
        },
        "images": { "original": original_url, "processed": processed_url, "annotated": annotated_url },
    });

    let thumb = jpeg_data_url(&annotated, 60);
    let mut hist = state.history.lock().await;
    hist.insert(0, serde_json::json!({
        "id": res["id"], "source": "ble", "count": r.people.len(), "sentence": sentence, "mode": "people", "thumb": thumb,
    }));
    hist.truncate(HISTORY_MAX);
    drop(hist);

    Ok(Json(res))
}

fn chrono_like_id() -> u64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0)
}

pub fn build_router(state: SharedState) -> Router {
    Router::new()
        .route("/api/connect", post(connect_handler))
        .route("/api/disconnect", post(disconnect_handler))
        .route("/api/state", get(state_handler))
        .route("/api/capture", post(capture_handler))
        .nest_service("/", ServeDir::new("../oculos_vision/web"))
        .with_state(state)
}
