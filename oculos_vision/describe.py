"""Turn detections into a short PT-BR summary of the main components of the image."""

from collections import defaultdict

# (singular, plural, gender) in COCO order
PT = [
    ("pessoa", "pessoas", "f"), ("bicicleta", "bicicletas", "f"), ("carro", "carros", "m"),
    ("moto", "motos", "f"), ("avião", "aviões", "m"), ("ônibus", "ônibus", "m"),
    ("trem", "trens", "m"), ("caminhão", "caminhões", "m"), ("barco", "barcos", "m"),
    ("semáforo", "semáforos", "m"), ("hidrante", "hidrantes", "m"), ("placa de pare", "placas de pare", "f"),
    ("parquímetro", "parquímetros", "m"), ("banco", "bancos", "m"), ("pássaro", "pássaros", "m"),
    ("gato", "gatos", "m"), ("cachorro", "cachorros", "m"), ("cavalo", "cavalos", "m"),
    ("ovelha", "ovelhas", "f"), ("vaca", "vacas", "f"), ("elefante", "elefantes", "m"),
    ("urso", "ursos", "m"), ("zebra", "zebras", "f"), ("girafa", "girafas", "f"),
    ("mochila", "mochilas", "f"), ("guarda-chuva", "guarda-chuvas", "m"), ("bolsa", "bolsas", "f"),
    ("gravata", "gravatas", "f"), ("mala", "malas", "f"), ("frisbee", "frisbees", "m"),
    ("esqui", "esquis", "m"), ("snowboard", "snowboards", "m"), ("bola", "bolas", "f"),
    ("pipa", "pipas", "f"), ("taco de beisebol", "tacos de beisebol", "m"),
    ("luva de beisebol", "luvas de beisebol", "f"), ("skate", "skates", "m"),
    ("prancha de surfe", "pranchas de surfe", "f"), ("raquete", "raquetes", "f"),
    ("garrafa", "garrafas", "f"), ("taça", "taças", "f"), ("copo", "copos", "m"),
    ("garfo", "garfos", "m"), ("faca", "facas", "f"), ("colher", "colheres", "f"),
    ("tigela", "tigelas", "f"), ("banana", "bananas", "f"), ("maçã", "maçãs", "f"),
    ("sanduíche", "sanduíches", "m"), ("laranja", "laranjas", "f"), ("brócolis", "brócolis", "m"),
    ("cenoura", "cenouras", "f"), ("cachorro-quente", "cachorros-quentes", "m"),
    ("pizza", "pizzas", "f"), ("rosquinha", "rosquinhas", "f"), ("bolo", "bolos", "m"),
    ("cadeira", "cadeiras", "f"), ("sofá", "sofás", "m"), ("planta", "plantas", "f"),
    ("cama", "camas", "f"), ("mesa", "mesas", "f"), ("vaso sanitário", "vasos sanitários", "m"),
    ("TV", "TVs", "f"), ("notebook", "notebooks", "m"), ("mouse", "mouses", "m"),
    ("controle remoto", "controles remotos", "m"), ("teclado", "teclados", "m"),
    ("celular", "celulares", "m"), ("micro-ondas", "micro-ondas", "m"), ("forno", "fornos", "m"),
    ("torradeira", "torradeiras", "f"), ("pia", "pias", "f"), ("geladeira", "geladeiras", "f"),
    ("livro", "livros", "m"), ("relógio", "relógios", "m"), ("vaso", "vasos", "m"),
    ("tesoura", "tesouras", "f"), ("ursinho de pelúcia", "ursinhos de pelúcia", "m"),
    ("secador", "secadores", "m"), ("escova de dente", "escovas de dente", "f"),
]

NUM = {2: "dois", 3: "três", 4: "quatro", 5: "cinco", 6: "seis", 7: "sete", 8: "oito", 9: "nove", 10: "dez"}
NUM_F = {2: "duas"}


def label(cls: int) -> str:
    return PT[cls][0] if 0 <= cls < len(PT) else str(cls)


def _qty(cls: int, n: int) -> str:
    s, p, g = PT[cls]
    if n == 1:
        return f"{'uma' if g == 'f' else 'um'} {s}"
    word = (NUM_F if g == "f" else {}).get(n) or NUM.get(n) or str(n)
    return f"{word} {p}"


def _where(xs: list[float]) -> str:
    zones = {("à esquerda" if x < 1 / 3 else "à direita" if x > 2 / 3 else "no centro") for x in xs}
    return zones.pop() if len(zones) == 1 else "espalhados pela cena"


def summarize(dets: list[dict], w: int, h: int, top: int = 5, brightness: float | None = None) -> dict:
    groups = defaultdict(list)
    for d in dets:
        groups[d["cls"]].append(d)
    items = []
    for cls, ds in groups.items():
        areas = [(d["box"][2] - d["box"][0]) * (d["box"][3] - d["box"][1]) / (w * h) for d in ds]
        xs = [((d["box"][0] + d["box"][2]) / 2) / w for d in ds]
        salience = sum(a * d["conf"] for a, d in zip(areas, ds))
        items.append({"cls": cls, "nome": label(cls), "qtd": len(ds), "onde": _where(xs),
                      "maior_area": round(max(areas), 3), "conf_max": round(max(d["conf"] for d in ds), 2),
                      "saliencia": salience})
    items.sort(key=lambda i: i["saliencia"], reverse=True)
    items = items[:top]

    parts = []
    for it in items:
        where = it["onde"]
        if it["qtd"] > 1 and where == "espalhados pela cena" and PT[it["cls"]][2] == "f":
            where = "espalhadas pela cena"
        close = it["maior_area"] > 0.30
        if close and where.startswith("espalhad"):
            frag = f"{_qty(it['cls'], it['qtd'])} em primeiro plano"
        elif close:
            frag = f"{_qty(it['cls'], it['qtd'])} em primeiro plano, {where}"
        else:
            frag = f"{_qty(it['cls'], it['qtd'])} {where}"
        parts.append(frag)

    if parts:
        if len(parts) > 1:
            sep = ", e " if "," in parts[-2] else " e "
            frase = "Vejo " + ", ".join(parts[:-1]) + sep + parts[-1] + "."
        else:
            frase = "Vejo " + parts[0] + "."
    else:
        frase = "Não identifiquei objetos conhecidos."
    if brightness is not None and brightness < 40:
        frase += " A imagem está muito escura."
    for it in items:
        it.pop("saliencia")
    return {"frase": frase, "componentes": items}
