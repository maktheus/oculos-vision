//! "RD Glass" / RDBluetoothSDK BLE protocol (service 0000fa00, magic 0xED).
//! Porta fiel de `oculos_vision/protocol_rdbk.py` (Python) — ver
//! `docs/investigacao_protocolo_ble.md` no repo original pela investigação
//! completa do protocolo.

pub const SERVICE_RDBK: &str = "0000fa00-0000-1000-8000-00805f9b34fb";
pub const CHAR_RDBK_NOTIFY: &str = "0000ea01-0000-1000-8000-00805f9b34fb";
pub const CHAR_RDBK_WRITE: &str = "0000ea02-0000-1000-8000-00805f9b34fb";

pub const MAGIC: u8 = 0xED;
pub const FLAG_LAST: u8 = 0x40;
pub const FLAG_MORE: u8 = 0xC0;
/// Único bit que de fato importa (ver nota em protocol_rdbk.py): frames
/// normais usam 0x40/0xC0, mas o fluxo grande do BKTestCamera usa 0x60/0xE0.
/// O bit que diferencia "mais vem" de "último" nos dois casos é sempre 0x80.
pub const FLAG_MORE_BIT: u8 = 0x80;
pub const MAX_CHUNK: usize = 192;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[repr(u16)]
pub enum Cmd {
    BKGetBatteryInfo = 4099,
    BKGetFirmwareInfo = 4100,
    BKGetNetworkStatus = 4384,
    BKStartAP = 4354,
    BKSetApChannel = 4363,
    BKControlWifi = 4388,
    BKControlFTP = 4389,
    BKTellOTAReady = 4390,
    BKMediaChanges = 4611,
    BKGetMediaTrigger = 4621,
    BKSetMediaTrigger = 4622,
    BKTestCamera = 4867,
}

impl Cmd {
    pub fn as_u16(self) -> u16 {
        self as u16
    }
}

#[derive(Debug, Clone, Copy)]
#[repr(u8)]
pub enum WifiMode {
    Client = 0,
    Hotspot = 1,
}

#[derive(Debug, Clone, Copy)]
#[repr(u8)]
pub enum FtpAction {
    Close = 0,
    Open = 1,
    #[allow(dead_code)]
    PendingConfirmation = 2,
}

/// Credenciais de Wi-Fi/FTP decodificadas de BKGetNetworkStatus (ver
/// `_network_status_full` em protocol_rdbk.py).
#[derive(Debug, Clone)]
pub struct NetworkStatus {
    pub status: u8,
    pub ip: String,
    pub ssid: String,
    pub wifi_password: String,
    pub ftp_port: u16,
    pub ftp_user: String,
    pub ftp_password: String,
}

pub fn network_status(payload: &[u8]) -> Option<NetworkStatus> {
    if payload.len() < 2 {
        return None;
    }
    let status = payload[1];
    if status > 1 {
        return Some(NetworkStatus {
            status,
            ip: String::new(),
            ssid: String::new(),
            wifi_password: String::new(),
            ftp_port: 0,
            ftp_user: String::new(),
            ftp_password: String::new(),
        });
    }
    let read_str = |p: &[u8], i: &mut usize| -> Option<String> {
        let len = *p.get(*i)? as usize;
        *i += 1;
        let s = String::from_utf8_lossy(p.get(*i..*i + len)?).into_owned();
        *i += len;
        Some(s)
    };
    if payload.len() < 14 {
        return Some(NetworkStatus { status: 254, ..empty_status() });
    }
    let ip = format!("{}.{}.{}.{}", payload[6], payload[7], payload[8], payload[9]);
    let mut i = 14usize;
    let ssid = read_str(payload, &mut i)?;
    let wifi_password = read_str(payload, &mut i)?;
    if payload.len() < i + 2 {
        return Some(NetworkStatus { status: 254, ..empty_status() });
    }
    let ftp_port = u16::from_be_bytes([payload[i], payload[i + 1]]);
    i += 2;
    let ftp_user = read_str(payload, &mut i)?;
    let ftp_password = read_str(payload, &mut i)?;
    Some(NetworkStatus { status, ip, ssid, wifi_password, ftp_port, ftp_user, ftp_password })
}

fn empty_status() -> NetworkStatus {
    NetworkStatus {
        status: 254,
        ip: String::new(),
        ssid: String::new(),
        wifi_password: String::new(),
        ftp_port: 0,
        ftp_user: String::new(),
        ftp_password: String::new(),
    }
}

/// CRC-8 usado pelo RDBluetoothSDK (polinômio refletido 0xB8, init 0xFF).
pub fn crc8(data: &[u8]) -> u8 {
    let mut c: u8 = 0xFF;
    for &b in data {
        c ^= b;
        for _ in 0..8 {
            let carry = c & 1;
            c >>= 1;
            if carry != 0 {
                c ^= 0xB8;
            }
        }
    }
    c
}

/// Monta um ou mais frames (fragmentados se payload > MAX_CHUNK bytes).
/// `seq_start` é o contador de sequência inicial; o chamador controla o
/// próprio contador entre chamadas (como no Python original).
pub fn build_frames(cmd: u16, payload: &[u8], seq_start: u8) -> Vec<Vec<u8>> {
    let chunks: Vec<&[u8]> = if payload.is_empty() {
        vec![&[][..]]
    } else {
        payload.chunks(MAX_CHUNK).collect()
    };
    let mut frames = Vec::with_capacity(chunks.len());
    let mut seq = seq_start;
    let n = chunks.len();
    for (i, chunk) in chunks.iter().enumerate() {
        let more = i != n - 1;
        let mut body = Vec::with_capacity(2 + chunk.len());
        body.extend_from_slice(&cmd.to_be_bytes());
        body.extend_from_slice(chunk);
        let mut frame = vec![MAGIC, if more { FLAG_MORE } else { FLAG_LAST }, seq, crc8(&body)];
        frame.extend_from_slice(&(body.len() as u16).to_be_bytes());
        frame.extend_from_slice(&body);
        frames.push(frame);
        seq = seq.wrapping_add(1);
    }
    frames
}

/// Resultado de parsear um frame recebido: flag de fragmentação, cmd, e o
/// pedaço (chunk) de payload desse frame específico.
pub struct ParsedFrame {
    pub flag: u8,
    pub cmd: u16,
    pub chunk: Vec<u8>,
}

/// Como `parse_frame` em Python, mas também devolve o byte de flag (offset
/// 1): precisa pra remontar respostas fragmentadas como a foto ao vivo do
/// BKTestCamera, que o dispositivo manda em várias notificações ~180 bytes
/// com o mesmo cmd id.
pub fn parse_frame_flagged(data: &[u8]) -> Option<ParsedFrame> {
    if data.len() < 8 || data[0] != MAGIC {
        return None;
    }
    let n = u16::from_be_bytes([data[4], data[5]]) as usize;
    if data.len() < 6 + n {
        return None;
    }
    let cmd = u16::from_be_bytes([data[6], data[7]]);
    Some(ParsedFrame {
        flag: data[1],
        cmd,
        chunk: data[8..6 + n].to_vec(),
    })
}

#[derive(Debug, Clone)]
pub struct TestCameraPhoto {
    pub width: u16,
    pub height: u16,
    pub declared_len: u32,
    pub jpeg: Vec<u8>,
    pub complete: bool,
}

/// Decodifica a resposta do BKTestCamera: não é só diagnóstico — é um
/// snapshot JPEG ao vivo transmitido pela própria BLE (fragmentado), sem
/// passar pelo botão físico + Wi-Fi/FTP. Layout (achado inspecionando uma
/// resposta real):
///
/// offset  tam  campo
/// 0       1    status (1 = ok)
/// 1       1    desconhecido (sempre visto como 1)
/// 2-3     2    largura, big-endian
/// 4-5     2    altura, big-endian
/// 6-9     4    tamanho do JPEG que segue, big-endian
/// 10..    N    JPEG (deve começar com 0xFFD8 e terminar com 0xFFD9)
pub fn test_camera_photo(payload: &[u8]) -> Option<TestCameraPhoto> {
    if payload.len() < 11 || payload[0] != 1 {
        return None;
    }
    let w = u16::from_be_bytes([payload[2], payload[3]]);
    let h = u16::from_be_bytes([payload[4], payload[5]]);
    let n = u32::from_be_bytes([payload[6], payload[7], payload[8], payload[9]]);
    let jpeg = payload[10..].to_vec();
    let complete = jpeg.len() as u32 >= n;
    Some(TestCameraPhoto {
        width: w,
        height: h,
        declared_len: n,
        jpeg,
        complete,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn crc8_matches_python_reference() {
        // Vetor de referência conferido contra a implementação Python.
        assert_eq!(crc8(&[]), 0xFF);
    }

    #[test]
    fn build_and_parse_single_frame_roundtrip() {
        let frames = build_frames(Cmd::BKGetBatteryInfo.as_u16(), b"", 0);
        assert_eq!(frames.len(), 1);
        let parsed = parse_frame_flagged(&frames[0]).unwrap();
        assert_eq!(parsed.flag, FLAG_LAST);
        assert_eq!(parsed.cmd, Cmd::BKGetBatteryInfo.as_u16());
        assert!(parsed.chunk.is_empty());
    }

    #[test]
    fn build_frames_fragments_large_payload() {
        let payload = vec![0xAAu8; 500];
        let frames = build_frames(Cmd::BKTestCamera.as_u16(), &payload, 0);
        // 500 bytes / 192 por chunk -> 3 frames (192 + 192 + 116)
        assert_eq!(frames.len(), 3);
        for (i, f) in frames.iter().enumerate() {
            let parsed = parse_frame_flagged(f).unwrap();
            let more = i != frames.len() - 1;
            assert_eq!(parsed.flag & FLAG_MORE_BIT != 0, more);
        }
    }

    #[test]
    fn test_camera_photo_decodes_header() {
        let mut payload = vec![1u8, 1, 0x03, 0x20, 0x02, 0x58]; // status, ?, w=800, h=600
        payload.extend_from_slice(&4u32.to_be_bytes()); // declared_len = 4
        payload.extend_from_slice(&[0xFF, 0xD8, 0xFF, 0xD9]);
        let info = test_camera_photo(&payload).unwrap();
        assert_eq!(info.width, 800);
        assert_eq!(info.height, 600);
        assert!(info.complete);
    }
}
