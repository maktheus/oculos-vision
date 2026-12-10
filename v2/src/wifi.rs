//! Transferência de foto dos óculos "RD Glass" pela rede Wi-Fi/FTP que eles
//! abrem. Porta de `oculos_vision/wifi_transfer.py`. Só Windows (usa `netsh
//! wlan`) — rede de segurança usada só quando BKTestCamera (captura ao vivo
//! via BLE) não responde.

use std::process::Command;
use std::time::{Duration, Instant};

use anyhow::{anyhow, Result};
use tracing::warn;

fn netsh(args: &[&str]) -> String {
    let out = Command::new("netsh").arg("wlan").args(args).output();
    match out {
        Ok(o) => String::from_utf8_lossy(&o.stdout).into_owned(),
        Err(_) => String::new(),
    }
}

fn current_ssid() -> Option<String> {
    let out = netsh(&["show", "interfaces"]);
    for line in out.lines() {
        let line = line.trim();
        if line.starts_with("SSID") && !line.contains("BSSID") {
            return line.split_once(':').map(|(_, v)| v.trim().to_string());
        }
    }
    None
}

fn add_profile(ssid: &str, password: &str) {
    let xml = format!(
        r#"<?xml version="1.0"?>
<WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1">
    <name>{ssid}</name>
    <SSIDConfig><SSID><name>{ssid}</name></SSID></SSIDConfig>
    <connectionType>ESS</connectionType>
    <connectionMode>manual</connectionMode>
    <MSM><security>
        <authEncryption><authentication>WPA2PSK</authentication><encryption>AES</encryption><useOneX>false</useOneX></authEncryption>
        <sharedKey><keyType>passPhrase</keyType><protected>false</protected><keyMaterial>{password}</keyMaterial></sharedKey>
    </security></MSM>
</WLANProfile>"#
    );
    let path = std::env::temp_dir().join(format!("oculos_vision_{ssid}.xml"));
    if std::fs::write(&path, xml).is_ok() {
        netsh(&["add", "profile", &format!("filename={}", path.display())]);
    }
}

fn fetch_latest_jpeg(host: &str, port: u16, user: &str, password: &str) -> Result<Option<Vec<u8>>> {
    use suppaftp::FtpStream;
    let mut ftp = FtpStream::connect(format!("{host}:{port}"))?;
    ftp.login(user, password)?;
    let mut files: Vec<String> = ftp
        .nlst(None)?
        .into_iter()
        .filter(|f| {
            let l = f.to_lowercase();
            l.ends_with(".jpg") || l.ends_with(".jpeg")
        })
        .collect();
    files.sort();
    let Some(latest) = files.last() else {
        return Ok(None);
    };
    let data = ftp.retr_as_buffer(latest)?;
    let _ = ftp.quit();
    Ok(Some(data.into_inner()))
}

/// Troca pra rede Wi-Fi dos óculos, baixa a foto mais recente por FTP, e
/// sempre tenta voltar pra rede original no final (mesmo se falhar) — o
/// Windows tende a trocar de volta sozinho pra uma rede com internet, então
/// o laço de conexão tenta de novo em vez de confiar numa única chamada.
pub async fn fetch_latest_photo(
    ssid: String,
    password: String,
    host: String,
    port: u16,
    user: String,
    ftp_password: String,
) -> Result<Option<Vec<u8>>> {
    tokio::task::spawn_blocking(move || fetch_latest_photo_sync(&ssid, &password, &host, port, &user, &ftp_password))
        .await
        .map_err(|e| anyhow!("{e}"))?
}

fn fetch_latest_photo_sync(
    ssid: &str,
    password: &str,
    host: &str,
    port: u16,
    user: &str,
    ftp_password: &str,
) -> Result<Option<Vec<u8>>> {
    if !cfg!(target_os = "windows") {
        return Err(anyhow!("Transferência por Wi-Fi só implementada no Windows (usa netsh)"));
    }
    let original_ssid = current_ssid();
    add_profile(ssid, password);
    let deadline = Instant::now() + Duration::from_secs(25);
    let mut last_connect = Instant::now() - Duration::from_secs(10);
    let mut jpeg = None;
    let result = (|| {
        netsh(&["connect", &format!("name={ssid}")]);
        last_connect = Instant::now();
        while Instant::now() < deadline {
            if current_ssid().as_deref() == Some(ssid) {
                match fetch_latest_jpeg(host, port, user, ftp_password) {
                    Ok(j) => {
                        jpeg = j;
                        break;
                    }
                    Err(e) => warn!("FTP falhou ({e}), tentando de novo"),
                }
            } else if last_connect.elapsed() > Duration::from_millis(2500) {
                netsh(&["connect", &format!("name={ssid}")]);
                last_connect = Instant::now();
            }
            std::thread::sleep(Duration::from_millis(300));
        }
    })();
    let _ = result;
    if let Some(orig) = original_ssid {
        netsh(&["connect", &format!("name={orig}")]);
    }
    Ok(jpeg)
}
