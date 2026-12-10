mod describe;
mod draw;
mod glasses;
mod people;
mod preprocess;
mod rdbk;
mod server;
mod vision;
mod wifi;

use std::sync::Arc;

#[tokio::main]
async fn main() {
    tracing_subscriber::fmt::init();
    let state = Arc::new(server::AppState::default());
    let app = server::build_router(state);
    let listener = tokio::net::TcpListener::bind("0.0.0.0:8766").await.unwrap();
    println!("oculos-vision v2 (Rust) ouvindo em http://127.0.0.1:8766");
    axum::serve(listener, app).await.unwrap();
}
