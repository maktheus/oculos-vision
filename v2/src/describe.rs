//! Transforma detecções em frases curtas em PT-BR. Porta de
//! `oculos_vision/describe.py` (resumo dos *outros* objetos COCO) e da
//! `people_sentence` de `oculos_vision/server.py` (frase da contagem de pessoas).

use std::collections::HashMap;

use crate::vision::Detection;

/// (singular, plural, gênero) na ordem das classes do COCO.
const PT: &[(&str, &str, char)] = &[
    ("pessoa", "pessoas", 'f'), ("bicicleta", "bicicletas", 'f'), ("carro", "carros", 'm'),
    ("moto", "motos", 'f'), ("avião", "aviões", 'm'), ("ônibus", "ônibus", 'm'),
    ("trem", "trens", 'm'), ("caminhão", "caminhões", 'm'), ("barco", "barcos", 'm'),
    ("semáforo", "semáforos", 'm'), ("hidrante", "hidrantes", 'm'), ("placa de pare", "placas de pare", 'f'),
    ("parquímetro", "parquímetros", 'm'), ("banco", "bancos", 'm'), ("pássaro", "pássaros", 'm'),
    ("gato", "gatos", 'm'), ("cachorro", "cachorros", 'm'), ("cavalo", "cavalos", 'm'),
    ("ovelha", "ovelhas", 'f'), ("vaca", "vacas", 'f'), ("elefante", "elefantes", 'm'),
    ("urso", "ursos", 'm'), ("zebra", "zebras", 'f'), ("girafa", "girafas", 'f'),
    ("mochila", "mochilas", 'f'), ("guarda-chuva", "guarda-chuvas", 'm'), ("bolsa", "bolsas", 'f'),
    ("gravata", "gravatas", 'f'), ("mala", "malas", 'f'), ("frisbee", "frisbees", 'm'),
    ("esqui", "esquis", 'm'), ("snowboard", "snowboards", 'm'), ("bola", "bolas", 'f'),
    ("pipa", "pipas", 'f'), ("taco de beisebol", "tacos de beisebol", 'm'),
    ("luva de beisebol", "luvas de beisebol", 'f'), ("skate", "skates", 'm'),
    ("prancha de surfe", "pranchas de surfe", 'f'), ("raquete", "raquetes", 'f'),
    ("garrafa", "garrafas", 'f'), ("taça", "taças", 'f'), ("copo", "copos", 'm'),
    ("garfo", "garfos", 'm'), ("faca", "facas", 'f'), ("colher", "colheres", 'f'),
    ("tigela", "tigelas", 'f'), ("banana", "bananas", 'f'), ("maçã", "maçãs", 'f'),
    ("sanduíche", "sanduíches", 'm'), ("laranja", "laranjas", 'f'), ("brócolis", "brócolis", 'm'),
    ("cenoura", "cenouras", 'f'), ("cachorro-quente", "cachorros-quentes", 'm'),
    ("pizza", "pizzas", 'f'), ("rosquinha", "rosquinhas", 'f'), ("bolo", "bolos", 'm'),
    ("cadeira", "cadeiras", 'f'), ("sofá", "sofás", 'm'), ("planta", "plantas", 'f'),
    ("cama", "camas", 'f'), ("mesa", "mesas", 'f'), ("vaso sanitário", "vasos sanitários", 'm'),
    ("TV", "TVs", 'f'), ("notebook", "notebooks", 'm'), ("mouse", "mouses", 'm'),
    ("controle remoto", "controles remotos", 'm'), ("teclado", "teclados", 'm'),
    ("celular", "celulares", 'm'), ("micro-ondas", "micro-ondas", 'm'), ("forno", "fornos", 'm'),
    ("torradeira", "torradeiras", 'f'), ("pia", "pias", 'f'), ("geladeira", "geladeiras", 'f'),
    ("livro", "livros", 'm'), ("relógio", "relógios", 'm'), ("vaso", "vasos", 'm'),
    ("tesoura", "tesouras", 'f'), ("ursinho de pelúcia", "ursinhos de pelúcia", 'm'),
    ("secador", "secadores", 'm'), ("escova de dente", "escovas de dente", 'f'),
];

fn num_word(n: usize) -> Option<&'static str> {
    Some(match n {
        2 => "dois", 3 => "três", 4 => "quatro", 5 => "cinco",
        6 => "seis", 7 => "sete", 8 => "oito", 9 => "nove", 10 => "dez",
        _ => return None,
    })
}
fn num_word_f(n: usize) -> Option<&'static str> {
    if n == 2 { Some("duas") } else { None }
}
/// Mesma tabela de `server.py::NUM_F`, inclui o 1 ("uma pessoa") pra `people_sentence`.
fn num_word_f_full(n: usize) -> Option<&'static str> {
    Some(match n {
        1 => "uma", 2 => "duas", 3 => "três", 4 => "quatro", 5 => "cinco",
        6 => "seis", 7 => "sete", 8 => "oito", 9 => "nove", 10 => "dez",
        _ => return None,
    })
}

pub fn label(cls: usize) -> String {
    PT.get(cls).map(|(s, _, _)| s.to_string()).unwrap_or_else(|| cls.to_string())
}

fn qty(cls: usize, n: usize) -> String {
    let Some(&(s, p, g)) = PT.get(cls) else { return format!("{n} obj. classe {cls}") };
    if n == 1 {
        return format!("{} {s}", if g == 'f' { "uma" } else { "um" });
    }
    let word = if g == 'f' { num_word_f(n) } else { None }
        .or_else(|| num_word(n))
        .map(str::to_string)
        .unwrap_or_else(|| n.to_string());
    format!("{word} {p}")
}

fn where_zone(xs: &[f32]) -> String {
    let mut zones: std::collections::HashSet<&'static str> = std::collections::HashSet::new();
    for &x in xs {
        zones.insert(if x < 1.0 / 3.0 { "à esquerda" } else if x > 2.0 / 3.0 { "à direita" } else { "no centro" });
    }
    if zones.len() == 1 {
        (*zones.iter().next().unwrap()).to_string()
    } else {
        "espalhados pela cena".to_string()
    }
}

pub struct SummaryItem {
    pub cls: usize,
    pub nome: String,
    pub qtd: usize,
    pub onde: String,
    pub maior_area: f32,
    pub conf_max: f32,
}

pub struct Summary {
    pub frase: String,
    pub componentes: Vec<SummaryItem>,
}

pub fn summarize(dets: &[Detection], w: u32, h: u32, top: usize) -> Summary {
    let (w, h) = (w as f32, h as f32);
    let mut groups: HashMap<usize, Vec<&Detection>> = HashMap::new();
    for d in dets {
        groups.entry(d.cls).or_default().push(d);
    }
    struct Item {
        cls: usize,
        qtd: usize,
        onde: String,
        maior_area: f32,
        conf_max: f32,
        saliencia: f32,
    }
    let mut items: Vec<Item> = groups
        .into_iter()
        .map(|(cls, ds)| {
            let areas: Vec<f32> = ds
                .iter()
                .map(|d| {
                    let [x1, y1, x2, y2] = d.box_xyxy;
                    (x2 - x1) * (y2 - y1) / (w * h)
                })
                .collect();
            let xs: Vec<f32> = ds.iter().map(|d| ((d.box_xyxy[0] + d.box_xyxy[2]) / 2.0) / w).collect();
            let saliencia: f32 = areas.iter().zip(&ds).map(|(a, d)| a * d.conf).sum();
            Item {
                cls,
                qtd: ds.len(),
                onde: where_zone(&xs),
                maior_area: areas.iter().cloned().fold(0.0, f32::max),
                conf_max: ds.iter().map(|d| d.conf).fold(0.0, f32::max),
                saliencia,
            }
        })
        .collect();
    items.sort_by(|a, b| b.saliencia.partial_cmp(&a.saliencia).unwrap());
    items.truncate(top);

    let mut parts = Vec::new();
    for it in &items {
        let (_, _, g) = PT.get(it.cls).copied().unwrap_or(("", "", 'm'));
        let mut onde = it.onde.clone();
        if it.qtd > 1 && onde == "espalhados pela cena" && g == 'f' {
            onde = "espalhadas pela cena".to_string();
        }
        let close = it.maior_area > 0.30;
        let frag = if close && onde.starts_with("espalhad") {
            format!("{} em primeiro plano", qty(it.cls, it.qtd))
        } else if close {
            format!("{} em primeiro plano, {onde}", qty(it.cls, it.qtd))
        } else {
            format!("{} {onde}", qty(it.cls, it.qtd))
        };
        parts.push(frag);
    }

    let frase = if parts.is_empty() {
        "Não identifiquei objetos conhecidos.".to_string()
    } else if parts.len() > 1 {
        let sep = if parts[parts.len() - 2].contains(',') { ", e " } else { " e " };
        format!("Vejo {}{}{}.", parts[..parts.len() - 1].join(", "), sep, parts[parts.len() - 1])
    } else {
        format!("Vejo {}.", parts[0])
    };

    let componentes = items
        .into_iter()
        .map(|it| SummaryItem {
            cls: it.cls,
            nome: label(it.cls),
            qtd: it.qtd,
            onde: it.onde,
            maior_area: (it.maior_area * 1000.0).round() / 1000.0,
            conf_max: (it.conf_max * 100.0).round() / 100.0,
        })
        .collect();
    Summary { frase, componentes }
}

/// Frase da contagem de pessoas (equivalente a `server.py::people_sentence`).
pub fn people_sentence(people: &[Detection], w: u32) -> String {
    let n = people.len();
    if n == 0 {
        return "Nenhuma pessoa na foto.".to_string();
    }
    let head = if n == 1 {
        "Uma pessoa na foto".to_string()
    } else {
        let word = num_word_f_full(n).map(str::to_string).unwrap_or_else(|| n.to_string());
        let mut s = format!("{word} pessoas na foto");
        s.get_mut(0..1).unwrap().make_ascii_uppercase();
        s
    };
    let mut left = 0usize;
    let mut center = 0usize;
    let mut right = 0usize;
    for p in people {
        let cx = (p.box_xyxy[0] + p.box_xyxy[2]) / 2.0 / w as f32;
        if cx < 1.0 / 3.0 {
            left += 1;
        } else if cx > 2.0 / 3.0 {
            right += 1;
        } else {
            center += 1;
        }
    }
    let used: Vec<(&str, usize)> = [("à esquerda", left), ("no centro", center), ("à direita", right)]
        .into_iter()
        .filter(|(_, v)| *v > 0)
        .collect();
    if used.len() == 1 {
        return format!("{head}, {}.", used[0].0);
    }
    let parts: Vec<String> = used
        .iter()
        .map(|(k, v)| format!("{} {k}", num_word_f_full(*v).map(str::to_string).unwrap_or_else(|| v.to_string())))
        .collect();
    format!("{head}: {} e {}.", parts[..parts.len() - 1].join(", "), parts[parts.len() - 1])
}
