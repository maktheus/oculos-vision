//! Contagem de pessoas: preprocess -> detect (com flip/TTA opcional) ->
//! NMS só da classe pessoa -> contagem. Porta de `oculos_vision/people.py`.

use image::RgbImage;

use crate::preprocess::bilateral_filter;
use crate::vision::{Detection, Detector};

pub const PERSON: usize = 0;

pub struct PeopleResult {
    pub people: Vec<Detection>,
    pub others: Vec<Detection>,
    pub processed: RgbImage,
    pub pre_steps: Vec<String>,
}

/// `denoise_bilateral`: liga o filtro bilateral (`DEFAULT_PRE` do Python usa
/// `denoise="bilateral"` por padrão; passar `false` equivale a `PreCfg()` vazio).
pub fn count_people(
    detector: &mut Detector,
    img: &RgbImage,
    denoise_bilateral: bool,
    tta: bool,
    conf: f32,
    want_others: bool,
) -> anyhow::Result<PeopleResult> {
    let mut pre_steps = Vec::new();
    let processed = if denoise_bilateral {
        pre_steps.push("bilateral".to_string());
        bilateral_filter(img, 5, 40.0, 5.0)
    } else {
        img.clone()
    };

    let classes: Option<Vec<usize>> = if want_others { None } else { Some(vec![PERSON]) };
    let mut dets = detector.detect(&processed, classes.as_deref())?;

    if tta {
        let flipped = image::imageops::flip_horizontal(&processed);
        let w = flipped.width() as f32;
        let flipped_dets = detector.detect(&flipped, Some(&[PERSON]))?;
        for d in flipped_dets {
            let [x1, y1, x2, y2] = d.box_xyxy;
            dets.push(Detection { cls: PERSON, conf: d.conf, box_xyxy: [w - x2, y1, w - x1, y2] });
        }
    }

    let mut people = Vec::new();
    let mut others = Vec::new();
    for d in dets {
        if d.cls == PERSON {
            people.push(d);
        } else {
            others.push(d);
        }
    }
    let kept = person_nms(people, 0.5);
    let people = kept
        .into_iter()
        .filter(|p| p.conf >= conf)
        .collect::<Vec<_>>();

    Ok(PeopleResult { people, others, processed, pre_steps })
}

fn person_nms(mut dets: Vec<Detection>, iou_thr: f32) -> Vec<Detection> {
    dets.sort_by(|a, b| b.conf.partial_cmp(&a.conf).unwrap());
    let mut kept: Vec<Detection> = Vec::new();
    'outer: for cand in dets {
        for k in &kept {
            if iou_xyxy(&cand.box_xyxy, &k.box_xyxy) > iou_thr {
                continue 'outer;
            }
        }
        kept.push(cand);
    }
    kept
}

fn iou_xyxy(a: &[f32; 4], b: &[f32; 4]) -> f32 {
    let ix1 = a[0].max(b[0]);
    let iy1 = a[1].max(b[1]);
    let ix2 = a[2].min(b[2]);
    let iy2 = a[3].min(b[3]);
    let iw = (ix2 - ix1).max(0.0);
    let ih = (iy2 - iy1).max(0.0);
    let inter = iw * ih;
    let area_a = (a[2] - a[0]) * (a[3] - a[1]);
    let area_b = (b[2] - b[0]) * (b[3] - b[1]);
    let union = area_a + area_b - inter;
    if union <= 0.0 { 0.0 } else { inter / union }
}
