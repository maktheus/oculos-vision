//! Detecção rápida de objetos: YOLO11n exportado pra ONNX, rodado com `ort`
//! (sem torch). Porta de `oculos_vision/vision.py`.

use std::path::{Path, PathBuf};

use anyhow::{anyhow, Context, Result};
use image::imageops::FilterType;
use image::{DynamicImage, RgbImage};
use ort::session::builder::GraphOptimizationLevel;
use ort::session::Session;
use ort::value::Tensor;

pub struct Detection {
    pub cls: usize,
    pub conf: f32,
    /// [x1, y1, x2, y2] em coordenadas da imagem original passada a `detect`.
    pub box_xyxy: [f32; 4],
}

pub struct Detector {
    session: Session,
    pub imgsz: u32,
    pub conf: f32,
    pub iou: f32,
}

/// Ambiente ONNX Runtime global: criado uma vez (carregando o
/// `onnxruntime.dll` do venv Python via `load-dynamic`) e mantido vivo pelo
/// resto do processo — `Session::builder` só precisa dele durante a criação,
/// mas um `Environment` derrubado "por baixo" invalida sessões já criadas.
fn environment() -> Result<&'static ort::environment::Environment> {
    static ENV: std::sync::OnceLock<Result<ort::environment::Environment, String>> = std::sync::OnceLock::new();
    let env = ENV.get_or_init(|| {
        ort::init_from(ort_dylib_path())
            .map_err(|e| e.to_string())?
            .build()
            .map_err(|e| e.to_string())
    });
    env.as_ref().map_err(|e| anyhow!("não consegui iniciar o ONNX Runtime: {e}"))
}

fn models_dir() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .expect("v2/ tem um diretório pai")
        .join("models")
}

/// Caminho do onnxruntime.dll: reaproveita o que já está instalado no venv
/// Python do projeto (`ort` com a feature `load-dynamic` carrega em runtime,
/// não precisa de .lib pra linkar — o que nos deixa usar o toolchain GNU).
fn ort_dylib_path() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .unwrap()
        .join(".venv/Lib/site-packages/onnxruntime/capi/onnxruntime.dll")
}

impl Detector {
    pub fn new(imgsz: u32, conf: f32, iou: f32, model_name: &str) -> Result<Self> {
        let path = models_dir().join(format!("{model_name}_{imgsz}.onnx"));
        if !path.exists() {
            return Err(anyhow!("modelo '{}' não encontrado em {:?}", path.display(), path.parent()));
        }
        let session = Session::builder(environment()?)
            .map_err(|e| anyhow!("{e}"))?
            .with_optimization_level(GraphOptimizationLevel::Level3)
            .map_err(|e| anyhow!("{e}"))?
            .with_intra_threads(num_cpus())
            .map_err(|e| anyhow!("{e}"))?
            .commit_from_file(&path)
            .map_err(|e| anyhow!("{e}"))
            .with_context(|| format!("carregando {}", path.display()))?;
        Ok(Self { session, imgsz, conf, iou })
    }

    /// Letterbox: redimensiona mantendo proporção e preenche com cinza (114),
    /// igual ao pré-processamento padrão do YOLO. Retorna (canvas RGB, escala, dx, dy).
    fn letterbox(&self, img: &RgbImage) -> (RgbImage, f32, u32, u32) {
        let (w, h) = (img.width(), img.height());
        let r = (self.imgsz as f32 / h as f32).min(self.imgsz as f32 / w as f32);
        let (nw, nh) = ((w as f32 * r).round() as u32, (h as f32 * r).round() as u32);
        let filter = if r < 1.0 { FilterType::Triangle } else { FilterType::CatmullRom };
        let resized = image::imageops::resize(img, nw.max(1), nh.max(1), filter);
        let (left, top) = ((self.imgsz - nw) / 2, (self.imgsz - nh) / 2);
        let mut canvas = RgbImage::from_pixel(self.imgsz, self.imgsz, image::Rgb([114, 114, 114]));
        image::imageops::overlay(&mut canvas, &resized, left as i64, top as i64);
        (canvas, r, left, top)
    }

    /// Detecta objetos em `img`. `classes`, se informado, filtra antes do NMS.
    pub fn detect(&mut self, img: &RgbImage, classes: Option<&[usize]>) -> Result<Vec<Detection>> {
        let (w, h) = (img.width(), img.height());
        let (canvas, r, dx, dy) = self.letterbox(img);

        let sz = self.imgsz as usize;
        let mut blob = vec![0f32; 3 * sz * sz];
        for (x, y, px) in canvas.enumerate_pixels() {
            let (x, y) = (x as usize, y as usize);
            blob[0 * sz * sz + y * sz + x] = px.0[0] as f32 / 255.0;
            blob[1 * sz * sz + y * sz + x] = px.0[1] as f32 / 255.0;
            blob[2 * sz * sz + y * sz + x] = px.0[2] as f32 / 255.0;
        }
        let input = Tensor::from_array(([1usize, 3, sz, sz], blob)).map_err(|e| anyhow!("{e}"))?;
        let input_name = self.session.inputs()[0].name().to_string();
        let outputs = self
            .session
            .run(ort::inputs![input_name => input])
            .map_err(|e| anyhow!("{e}"))?;
        let (shape, data) = outputs[0].try_extract_tensor::<f32>().map_err(|e| anyhow!("{e}"))?;
        // shape: [1, 4+nc, N] -> iteramos N candidatos de 4+nc valores cada.
        let nc_plus4 = shape[1] as usize;
        let n = shape[2] as usize;
        let nc = nc_plus4 - 4;

        let mut boxes_by_cls: std::collections::HashMap<usize, Vec<(f32, [f32; 4])>> =
            std::collections::HashMap::new();
        for i in 0..n {
            let cx = data[0 * n + i];
            let cy = data[1 * n + i];
            let bw = data[2 * n + i];
            let bh = data[3 * n + i];
            let mut best_c = 0usize;
            let mut best_s = f32::MIN;
            for c in 0..nc {
                let s = data[(4 + c) * n + i];
                if s > best_s {
                    best_s = s;
                    best_c = c;
                }
            }
            if best_s < self.conf {
                continue;
            }
            if let Some(allowed) = classes {
                if !allowed.contains(&best_c) {
                    continue;
                }
            }
            let x1 = cx - bw / 2.0;
            let y1 = cy - bh / 2.0;
            boxes_by_cls.entry(best_c).or_default().push((best_s, [x1, y1, bw, bh]));
        }

        let mut dets = Vec::new();
        for (cls, mut cands) in boxes_by_cls {
            let keep = nms(&mut cands, self.iou);
            for (score, xywh) in keep {
                let x1 = ((xywh[0] - dx as f32) / r).clamp(0.0, w as f32);
                let y1 = ((xywh[1] - dy as f32) / r).clamp(0.0, h as f32);
                let x2 = ((xywh[0] + xywh[2] - dx as f32) / r).clamp(0.0, w as f32);
                let y2 = ((xywh[1] + xywh[3] - dy as f32) / r).clamp(0.0, h as f32);
                dets.push(Detection { cls, conf: score, box_xyxy: [x1, y1, x2, y2] });
            }
        }
        Ok(dets)
    }
}

/// NMS clássico (greedy, maior score primeiro) para uma única classe.
/// Consome `boxes` e devolve os mantidos; cada item é (score, [x,y,w,h]).
fn nms(boxes: &mut Vec<(f32, [f32; 4])>, iou_thr: f32) -> Vec<(f32, [f32; 4])> {
    boxes.sort_by(|a, b| b.0.partial_cmp(&a.0).unwrap());
    let mut kept: Vec<(f32, [f32; 4])> = Vec::new();
    'outer: for cand in boxes.drain(..) {
        for (_, k) in &kept {
            if iou(&cand.1, k) > iou_thr {
                continue 'outer;
            }
        }
        kept.push(cand);
    }
    kept
}

fn iou(a: &[f32; 4], b: &[f32; 4]) -> f32 {
    let (ax1, ay1, ax2, ay2) = (a[0], a[1], a[0] + a[2], a[1] + a[3]);
    let (bx1, by1, bx2, by2) = (b[0], b[1], b[0] + b[2], b[1] + b[3]);
    let ix1 = ax1.max(bx1);
    let iy1 = ay1.max(by1);
    let ix2 = ax2.min(bx2);
    let iy2 = ay2.min(by2);
    let iw = (ix2 - ix1).max(0.0);
    let ih = (iy2 - iy1).max(0.0);
    let inter = iw * ih;
    let area_a = (ax2 - ax1) * (ay2 - ay1);
    let area_b = (bx2 - bx1) * (by2 - by1);
    let union = area_a + area_b - inter;
    if union <= 0.0 { 0.0 } else { inter / union }
}

pub fn decode(data: &[u8]) -> Result<RgbImage> {
    let img = image::load_from_memory(data).context("imagem inválida/corrompida")?;
    Ok(match img {
        DynamicImage::ImageRgb8(rgb) => rgb,
        other => other.to_rgb8(),
    })
}

fn num_cpus() -> usize {
    std::thread::available_parallelism().map(|n| n.get()).unwrap_or(2)
}
