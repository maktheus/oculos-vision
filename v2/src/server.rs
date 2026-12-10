//! Servidor HTTP (axum), equivalente a `oculos_vision/server.py` (aiohttp).
//! Serve a mesma UI estática e expõe /api/connect, /api/disconnect,
//! /api/state e /api/capture (BLE + contagem de pessoas via YOLO11n/ort).

use std::collections::HashMap;
use std::sync::Arc;

use axum::extract::State;
use axum::routing::{get, post};
use axum::{Json, Router};
use base64::Engine;
use serde::{Deserialize, Serialize};
use sha1::{Digest, Sha1};
use tokio::sync::Mutex;
use tower_http::services::ServeDir;
use tracing::info;

use crate::describe::{people_sentence, summarize};
use crate::glasses::RdbkGlasses;
use crate::people::count_people;
use crate::vision::{self, Detector};

const DEFAULT_CONF: f32 = 0.25;
const DETECTOR_CONF: f32 = 0.05; // limiar baixo no modelo; o filtro "de verdade" é o DEFAULT_CONF acima, como em server.py::State.detector

fn imgsz_for(w: u32, h: u32) -> u32 {
    if w.max(h) <= 320 { 256 } else { 640 }
}

#[derive(Default)]
pub struct AppState {
    pub glasses: Mutex<Option<RdbkGlasses>>,
    pub last_photo_hash: Mutex<Option<String>>,
    pub detectors: Mutex<HashMap<u32, Detector>>,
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
    Ok(Json(ConnectResp {
        ok: true,
        device: serde_json::json!({ "address": req.address, "battery": battery, "family": "rdbk" }),
    }))
}

async fn disconnect_handler(State(state): State<SharedState>) -> Json<serde_json::Value> {
    if let Some(g) = state.glasses.lock().await.take() {
        let _ = g.disconnect().await;
    }
    Json(serde_json::json!({ "ok": true }))
}

async fn state_handler(State(state): State<SharedState>) -> Json<serde_json::Value> {
    let connected = state.glasses.lock().await.is_some();
    Json(serde_json::json!({ "connected": connected, "mock": false }))
}

async fn capture_handler(
    State(state): State<SharedState>,
) -> Result<Json<serde_json::Value>, (axum::http::StatusCode, Json<ErrorResp>)> {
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

    let hash = format!("{:x}", Sha1::digest(&jpeg));
    let mut last = state.last_photo_hash.lock().await;
    let skip = last.as_deref() == Some(hash.as_str());
    *last = Some(hash);
    drop(last);

    let img = vision::decode(&jpeg).map_err(|e| {
        (axum::http::StatusCode::BAD_REQUEST, Json(ErrorResp { error: e.to_string() }))
    })?;
    let (w, h) = (img.width(), img.height());
    let sz = imgsz_for(w, h);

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

    let sentence = people_sentence(&r.people, w);
    let others: Vec<_> = r.others.into_iter().filter(|d| d.conf >= 0.35).collect();
    let summ = summarize(&others, w, h, 4);
    let others_sentence = if others.is_empty() {
        String::new()
    } else {
        summ.frase.replacen("Vejo", "Também vejo", 1)
    };

    let b64 = base64::engine::general_purpose::STANDARD.encode(&jpeg);
    let people_json: Vec<_> = r
        .people
        .iter()
        .map(|p| serde_json::json!({ "box": p.box_xyxy, "conf": (p.conf * 1000.0).round() / 1000.0 }))
        .collect();

    Ok(Json(serde_json::json!({
        "mode": "people",
        "count": r.people.len(),
        "sentence": sentence,
        "others_sentence": others_sentence,
        "people": people_json,
        "size": [w, h],
        "bytes": jpeg.len(),
        "pre_steps": r.pre_steps,
        "pre_on": true,
        "skip": skip,
        "images": { "original": format!("data:image/jpeg;base64,{b64}") },
    })))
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
