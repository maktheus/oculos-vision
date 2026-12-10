//! Pré-processamento ajustado pra miniatura BLE dos óculos (pequena, bem
//! comprimida em JPEG). Porta de `oculos_vision/preprocess.py` — só a parte
//! usada por padrão em produção (filtro bilateral); gamma/CLAHE/upscale/sharpen
//! não foram portados ainda porque `DEFAULT_PRE` do Python não os liga.

use image::RgbImage;

/// Filtro bilateral tipo OpenCV `bilateralFilter(img, d=5, sigmaColor=40,
/// sigmaSpace=5)`: suaviza ruído de blocagem/ringing do JPEG preservando
/// bordas, pesando vizinhos pela distância espacial E pela distância de cor.
pub fn bilateral_filter(img: &RgbImage, diameter: i32, sigma_color: f32, sigma_space: f32) -> RgbImage {
    let radius = diameter / 2;
    let (w, h) = (img.width() as i32, img.height() as i32);
    let mut out = RgbImage::new(img.width(), img.height());

    let gauss_space = |dx: i32, dy: i32| -> f32 {
        let d2 = (dx * dx + dy * dy) as f32;
        (-d2 / (2.0 * sigma_space * sigma_space)).exp()
    };
    let gauss_color = |d2: f32| -> f32 { (-d2 / (2.0 * sigma_color * sigma_color)).exp() };

    for y in 0..h {
        for x in 0..w {
            let center = img.get_pixel(x as u32, y as u32).0;
            let mut acc = [0f32; 3];
            let mut wsum = 0f32;
            for dy in -radius..=radius {
                let ny = y + dy;
                if ny < 0 || ny >= h {
                    continue;
                }
                for dx in -radius..=radius {
                    let nx = x + dx;
                    if nx < 0 || nx >= w {
                        continue;
                    }
                    let p = img.get_pixel(nx as u32, ny as u32).0;
                    let cd2 = ((p[0] as f32 - center[0] as f32).powi(2)
                        + (p[1] as f32 - center[1] as f32).powi(2)
                        + (p[2] as f32 - center[2] as f32).powi(2))
                        / 3.0;
                    let weight = gauss_space(dx, dy) * gauss_color(cd2);
                    acc[0] += p[0] as f32 * weight;
                    acc[1] += p[1] as f32 * weight;
                    acc[2] += p[2] as f32 * weight;
                    wsum += weight;
                }
            }
            let px = if wsum > 0.0 {
                [(acc[0] / wsum).round() as u8, (acc[1] / wsum).round() as u8, (acc[2] / wsum).round() as u8]
            } else {
                center
            };
            out.put_pixel(x as u32, y as u32, image::Rgb(px));
        }
    }
    out
}
