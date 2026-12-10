//! Lado BLE: conecta nos óculos "RD Glass" e dispara o BKTestCamera (foto ao
//! vivo). Porta de `oculos_vision/glasses.py` (classe `RDBKGlasses`), usando
//! `btleplug` no lugar de `bleak`.

use std::collections::HashMap;
use std::sync::Arc;
use std::time::{Duration, Instant};

use anyhow::{anyhow, Context, Result};
use btleplug::api::{Central, Characteristic, Manager as _, Peripheral as _, ScanFilter, WriteType};
use btleplug::platform::{Manager, Peripheral};
use futures::StreamExt;
use tokio::sync::{oneshot, Mutex};
use tracing::{debug, info, warn};

use crate::rdbk::{self, Cmd};

pub struct Timings {
    pub shutter_ms: f64,
    pub error: Option<String>,
}

struct Waiters {
    seq: u8,
    frag_cmd: Option<u16>,
    frag_buf: Vec<u8>,
    pending: HashMap<u16, oneshot::Sender<Vec<u8>>>,
    battery: i32,
}

/// Cliente BLE para o protocolo "RD Glass" (serviço 0000fa00, magic 0xED).
/// Só cobre o que o oculos-vision v2 precisa: bateria e BKTestCamera.
pub struct RdbkGlasses {
    peripheral: Peripheral,
    write_char: Characteristic,
    state: Arc<Mutex<Waiters>>,
}

impl RdbkGlasses {
    /// Conecta por endereço (ex. "C8:47:8C:16:31:DF"). Os óculos aceitam só
    /// 1 conexão BLE por vez — feche o app do celular antes de testar.
    pub async fn connect(address: &str) -> Result<Self> {
        let manager = Manager::new().await?;
        let adapters = manager.adapters().await?;
        let adapter = adapters
            .into_iter()
            .next()
            .ok_or_else(|| anyhow!("nenhum adaptador Bluetooth encontrado"))?;

        adapter.start_scan(ScanFilter::default()).await?;
        tokio::time::sleep(Duration::from_secs(2)).await;

        let target = address.to_uppercase();
        let peripheral = find_peripheral(&adapter, &target)
            .await
            .with_context(|| format!("óculos {target} não encontrados no scan BLE"))?;

        adapter.stop_scan().await.ok();

        connect_with_retry(&peripheral, 3).await?;
        peripheral.discover_services().await?;

        let chars = peripheral.characteristics();
        let write_char = chars
            .iter()
            .find(|c| c.uuid == rdbk_char_uuid(rdbk::CHAR_RDBK_WRITE))
            .cloned()
            .ok_or_else(|| anyhow!("característica ea02 (write) não encontrada — não é família RD Glass"))?;
        let notify_char = chars
            .iter()
            .find(|c| c.uuid == rdbk_char_uuid(rdbk::CHAR_RDBK_NOTIFY))
            .cloned()
            .ok_or_else(|| anyhow!("característica ea01 (notify) não encontrada — não é família RD Glass"))?;

        peripheral.subscribe(&notify_char).await?;

        let state = Arc::new(Mutex::new(Waiters {
            seq: 0,
            frag_cmd: None,
            frag_buf: Vec::new(),
            pending: HashMap::new(),
            battery: -1,
        }));

        spawn_notification_loop(peripheral.clone(), state.clone());

        info!("RD Glass conectado: {target}");
        Ok(Self {
            peripheral,
            write_char,
            state,
        })
    }

    pub async fn disconnect(&self) -> Result<()> {
        self.peripheral.disconnect().await?;
        Ok(())
    }

    /// Manda um comando e espera a resposta com o mesmo cmd id.
    async fn send(&self, cmd: Cmd, payload: &[u8], wait: Duration) -> Result<Option<Vec<u8>>> {
        let (tx, rx) = oneshot::channel();
        let seq_start;
        {
            let mut st = self.state.lock().await;
            st.pending.insert(cmd.as_u16(), tx);
            seq_start = st.seq;
        }
        let frames = rdbk::build_frames(cmd.as_u16(), payload, seq_start);
        {
            let mut st = self.state.lock().await;
            st.seq = st.seq.wrapping_add(frames.len() as u8);
        }
        for frame in frames {
            self.peripheral
                .write(&self.write_char, &frame, WriteType::WithResponse)
                .await?;
        }
        match tokio::time::timeout(wait, rx).await {
            Ok(Ok(payload)) => Ok(Some(payload)),
            Ok(Err(_)) => Ok(None), // sender dropped
            Err(_) => {
                self.state.lock().await.pending.remove(&cmd.as_u16());
                warn!("sem resposta para cmd={:?} em {:?}", cmd, wait);
                Ok(None)
            }
        }
    }

    pub async fn get_battery(&self) -> Result<i32> {
        if let Some(payload) = self
            .send(Cmd::BKGetBatteryInfo, &[], Duration::from_secs(3))
            .await?
        {
            if let Some(&b) = payload.first() {
                self.state.lock().await.battery = b as i32;
            }
        }
        Ok(self.state.lock().await.battery)
    }

    /// Dispara BKTestCamera: tira uma foto AO VIVO e a recebe inteira por
    /// BLE, sem botão físico. Cada chamada é um obturador real de novo, não
    /// um reenvio — ver nota em glasses.py / docs/investigacao_protocolo_ble.md.
    pub async fn capture_live(&self, timeout: Duration) -> (Option<Vec<u8>>, Timings) {
        let t0 = Instant::now();
        let payload = match self.send(Cmd::BKTestCamera, &[], timeout).await {
            Ok(p) => p,
            Err(e) => {
                return (
                    None,
                    Timings {
                        shutter_ms: t0.elapsed().as_secs_f64() * 1e3,
                        error: Some(e.to_string()),
                    },
                )
            }
        };
        let shutter_ms = t0.elapsed().as_secs_f64() * 1e3;
        let Some(payload) = payload else {
            return (
                None,
                Timings {
                    shutter_ms,
                    error: Some("BKTestCamera não respondeu".into()),
                },
            );
        };
        let Some(info) = rdbk::test_camera_photo(&payload) else {
            return (
                None,
                Timings {
                    shutter_ms,
                    error: Some(format!("BKTestCamera: resposta inesperada ({} bytes)", payload.len())),
                },
            );
        };
        if !info.complete {
            warn!(
                "BKTestCamera: JPEG incompleto ({} de {} bytes declarados)",
                info.jpeg.len(),
                info.declared_len
            );
        }
        (
            Some(info.jpeg),
            Timings {
                shutter_ms,
                error: None,
            },
        )
    }

    pub async fn get_network_status(&self) -> Result<Option<rdbk::NetworkStatus>> {
        let payload = self.send(Cmd::BKGetNetworkStatus, &[], Duration::from_secs(5)).await?;
        Ok(payload.and_then(|p| rdbk::network_status(&p)))
    }

    pub async fn control_wifi(&self, mode: rdbk::WifiMode, enabled: bool) -> Result<()> {
        self.send(Cmd::BKControlWifi, &[mode as u8, enabled as u8], Duration::from_secs(5)).await?;
        Ok(())
    }

    pub async fn start_ap(&self) -> Result<()> {
        self.send(Cmd::BKStartAP, &[], Duration::from_secs(5)).await?;
        Ok(())
    }

    pub async fn control_ftp(&self, action: rdbk::FtpAction) -> Result<()> {
        self.send(Cmd::BKControlFTP, &[action as u8], Duration::from_secs(5)).await?;
        Ok(())
    }

    /// Liga o hotspot Wi-Fi + servidor FTP dos óculos e lê de volta as
    /// credenciais necessárias pra baixar fotos por Wi-Fi. Não baixa nada
    /// por si só — ver `wifi::fetch_latest_photo`.
    pub async fn enable_photo_wifi_ftp(&self) -> Result<Option<rdbk::NetworkStatus>> {
        self.control_wifi(rdbk::WifiMode::Hotspot, true).await?;
        self.start_ap().await?;
        self.control_ftp(rdbk::FtpAction::Open).await?;
        self.get_network_status().await
    }

    /// Compatível com a interface antiga (`capture_thumbnail` do HeyCyan):
    /// tenta primeiro `capture_live()` (foto ao vivo via BKTestCamera,
    /// ~1-2s, sem trocar a rede Wi-Fi do PC); se não responder, cai pro
    /// caminho Wi-Fi/FTP (foto já salva no cartão, dispara só no botão
    /// físico, ~4-5s) como rede de segurança.
    pub async fn capture_thumbnail(&self) -> (Option<Vec<u8>>, Timings) {
        let (jpeg, t) = self.capture_live(Duration::from_secs(12)).await;
        if jpeg.is_some() {
            return (jpeg, t);
        }
        warn!("capture_live() falhou ({:?}), caindo para Wi-Fi/FTP", t.error);
        let t0 = Instant::now();
        let info = match self.enable_photo_wifi_ftp().await {
            Ok(Some(info)) if info.status <= 1 => info,
            Ok(_) => {
                return (
                    None,
                    Timings { shutter_ms: t0.elapsed().as_secs_f64() * 1e3, error: Some("Não consegui ligar o Wi-Fi/FTP dos óculos".into()) },
                )
            }
            Err(e) => return (None, Timings { shutter_ms: t0.elapsed().as_secs_f64() * 1e3, error: Some(e.to_string()) }),
        };
        match crate::wifi::fetch_latest_photo(
            info.ssid,
            info.wifi_password,
            info.ip,
            info.ftp_port,
            info.ftp_user,
            info.ftp_password,
        )
        .await
        {
            Ok(Some(jpeg)) => (Some(jpeg), Timings { shutter_ms: t0.elapsed().as_secs_f64() * 1e3, error: None }),
            Ok(None) => (None, Timings { shutter_ms: t0.elapsed().as_secs_f64() * 1e3, error: Some("Wi-Fi/FTP: nenhuma foto encontrada".into()) }),
            Err(e) => (None, Timings { shutter_ms: t0.elapsed().as_secs_f64() * 1e3, error: Some(e.to_string()) }),
        }
    }
}

fn rdbk_char_uuid(s: &str) -> uuid::Uuid {
    uuid::Uuid::parse_str(s).expect("UUID válido")
}

async fn find_peripheral(
    adapter: &btleplug::platform::Adapter,
    address: &str,
) -> Result<Peripheral> {
    for _ in 0..10 {
        for p in adapter.peripherals().await? {
            if let Some(props) = p.properties().await? {
                if props.address.to_string().to_uppercase() == address {
                    return Ok(p);
                }
            }
        }
        tokio::time::sleep(Duration::from_millis(500)).await;
    }
    Err(anyhow!("não achado"))
}

/// Pareamento BLE é instável por natureza (adapter ocupado, dispositivo só
/// aceita 1 conexão, rádio ainda "acordando"). Tenta de novo com backoff
/// crescente em vez de falhar na primeira tentativa.
async fn connect_with_retry(peripheral: &Peripheral, attempts: u32) -> Result<()> {
    let mut last_err = None;
    for i in 1..=attempts {
        match peripheral.connect().await {
            Ok(()) => return Ok(()),
            Err(e) => {
                warn!("connect() falhou (tentativa {i}/{attempts}): {e}");
                last_err = Some(e);
                if i < attempts {
                    tokio::time::sleep(Duration::from_millis(1000 * i as u64)).await;
                }
            }
        }
    }
    Err(anyhow!(
        "Não conectou após {attempts} tentativas: {:?}. Verifique se o app do celular está fechado \
         (óculos aceitam só 1 conexão BLE) e se os óculos estão ligados e no alcance.",
        last_err
    ))
}

fn spawn_notification_loop(peripheral: Peripheral, state: Arc<Mutex<Waiters>>) {
    tokio::spawn(async move {
        let mut stream = match peripheral.notifications().await {
            Ok(s) => s,
            Err(e) => {
                warn!("não consegui abrir stream de notificações: {e}");
                return;
            }
        };
        while let Some(event) = stream.next().await {
            let parsed = match rdbk::parse_frame_flagged(&event.value) {
                Some(p) => p,
                None => {
                    debug!("RX (não reconhecido): {}", hex(&event.value));
                    continue;
                }
            };
            let mut st = state.lock().await;
            let payload = if parsed.flag & rdbk::FLAG_MORE_BIT != 0 {
                if st.frag_cmd.is_some() && st.frag_cmd != Some(parsed.cmd) {
                    warn!(
                        "fragmento de cmd={} chegou com remontagem de cmd={:?} pendente; descartando a anterior",
                        parsed.cmd, st.frag_cmd
                    );
                    st.frag_buf.clear();
                }
                st.frag_cmd = Some(parsed.cmd);
                st.frag_buf.extend_from_slice(&parsed.chunk);
                continue;
            } else if st.frag_cmd == Some(parsed.cmd) {
                st.frag_buf.extend_from_slice(&parsed.chunk);
                let payload = std::mem::take(&mut st.frag_buf);
                st.frag_cmd = None;
                payload
            } else {
                parsed.chunk
            };
            debug!("RX cmd={} payload={} bytes", parsed.cmd, payload.len());
            if parsed.cmd == Cmd::BKGetBatteryInfo.as_u16() {
                if let Some(&b) = payload.first() {
                    st.battery = b as i32;
                }
            }
            if let Some(tx) = st.pending.remove(&parsed.cmd) {
                let _ = tx.send(payload);
            }
        }
    });
}

fn hex(data: &[u8]) -> String {
    data.iter().map(|b| format!("{b:02x}")).collect()
}
