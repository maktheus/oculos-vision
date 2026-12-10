//! Servidor HTTP (axum), equivalente a `oculos_vision/server.py` (aiohttp).
//! Serve a mesma UI estática e expõe /api/connect, /api/disconnect,
//! /api/state e /api/capture. A inferência YOLO (contagem de pessoas) ainda
//! não foi portada — ver TODO em `capture_handler`.

use std::sync::Arc;
use std::time::Duration;

use axum::extract::State;
use axum::routing::{get, post};
use axum::{Json, Router};
use base64::Engine;
use serde::{Deserialize, Serialize};
use sha1::{Digest, Sha1};
use tokio::sync::Mutex;
use tower_http::services::ServeDir;
use tracing::info;

use crate::glasses::RdbkGlasses;

#[derive(Default)]
pub struct AppState {
    pub glasses: Mutex<Option<RdbkGlasses>>,
    pub last_photo_hash: Mutex<Option<String>>,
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

#[derive(Serialize)]
struct CaptureResp {
    bytes: usize,
    timings: serde_json::Value,
    image_b64: String,
    skip: bool,
}

/// TODO (pendente, próximo passo do v2): portar o pipeline de visão
/// (preprocess.py + people.py + vision.py — YOLO11n ONNX via a crate `ort`,
/// NMS da classe pessoa, describe.py pra frase PT-BR). Por ora devolve só a
/// foto + tempos, igual o Python fazia antes de ter visão computacional.
async fn capture_handler(
    State(state): State<SharedState>,
) -> Result<Json<CaptureResp>, (axum::http::StatusCode, Json<ErrorResp>)> {
    let guard = state.glasses.lock().await;
    let Some(glasses) = guard.as_ref() else {
        return Err((
            axum::http::StatusCode::BAD_REQUEST,
            Json(ErrorResp { error: "Conecte os óculos primeiro".into() }),
        ));
    };
    let (jpeg, t) = glasses.capture_live(Duration::from_secs(15)).await;
    let Some(jpeg) = jpeg else {
        return Err((
            axum::http::StatusCode::GATEWAY_TIMEOUT,
            Json(ErrorResp {
                error: t.error.unwrap_or_else(|| "captura falhou".into()),
            }),
        ));
    };

    let hash = format!("{:x}", Sha1::digest(&jpeg));
    let mut last = state.last_photo_hash.lock().await;
    let skip = last.as_deref() == Some(hash.as_str());
    *last = Some(hash);
    drop(last);

    let b64 = base64::engine::general_purpose::STANDARD.encode(&jpeg);
    info!("captura: {} bytes, shutter_ms={:.0}", jpeg.len(), t.shutter_ms);
    Ok(Json(CaptureResp {
        bytes: jpeg.len(),
        timings: serde_json::json!({ "shutter_ms": t.shutter_ms }),
        image_b64: format!("data:image/jpeg;base64,{b64}"),
        skip,
    }))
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
