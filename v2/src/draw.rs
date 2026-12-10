//! Desenho simples de caixas sobre a imagem pra exibir na UI. Porta
//! simplificada de `draw_people` em `oculos_vision/server.py` (sem o texto
//! de confiança sobre a caixa, só o retângulo).

use image::{Rgb, RgbImage};

use crate::vision::Detection;

fn rect(img: &mut RgbImage, box_xyxy: [f32; 4], color: Rgb<u8>, thickness: u32) {
    let (w, h) = (img.width() as i32, img.height() as i32);
    let x1 = (box_xyxy[0] as i32).clamp(0, w - 1);
    let y1 = (box_xyxy[1] as i32).clamp(0, h - 1);
    let x2 = (box_xyxy[2] as i32).clamp(0, w - 1);
    let y2 = (box_xyxy[3] as i32).clamp(0, h - 1);
    let t = thickness as i32;
    for ty in 0..t {
        for x in x1..=x2 {
            if y1 + ty < h { img.put_pixel(x as u32, (y1 + ty) as u32, color); }
            if y2 - ty >= 0 { img.put_pixel(x as u32, (y2 - ty) as u32, color); }
        }
    }
    for tx in 0..t {
        for y in y1..=y2 {
            if x1 + tx < w { img.put_pixel((x1 + tx) as u32, y as u32, color); }
            if x2 - tx >= 0 { img.put_pixel((x2 - tx) as u32, y as u32, color); }
        }
    }
}

/// Verde pras pessoas (classe de interesse), cinza pros outros objetos.
pub fn annotate(img: &RgbImage, people: &[Detection], others: &[Detection]) -> RgbImage {
    let mut out = img.clone();
    for o in others.iter().take(8) {
        rect(&mut out, o.box_xyxy, Rgb([160, 160, 160]), 1);
    }
    for p in people {
        rect(&mut out, p.box_xyxy, Rgb([60, 220, 120]), 2);
    }
    out
}
