"""Which file layout lets SurfSense find the right passage most often?

Cuts files as SurfSense 2.4.0 does (chonkie's RecursiveChunker, 480 tokens of bge-small's
tokenizer, headings first) and ranks passages as it does (cosine blended with the share of
the question's words, 20 candidates from each side). The lectures are Michael Faraday's
"The Chemical History of a Candle", public domain, turned into caption lines.

    uv run --with tokenizers==0.23.2 --with chonkie==1.7.0 --with onnxruntime --with numpy \
        python tests/layout/measure.py granite
"""

import re
import sys
import urllib.request
from pathlib import Path

import numpy as np
import onnxruntime
from chonkie import RecursiveChunker, RecursiveLevel, RecursiveRules
from tokenizers import Tokenizer

from yt2md import render, text

HF = "https://huggingface.co"
MODELS = {  # url, dimensions, how a vector is taken, weight of meaning in SurfSense
    "granite": (f"{HF}/onnx-community/granite-embedding-311m-multilingual-r2-ONNX/resolve/8f039f21d4181327268271bea4b11ddcc7eef88d", "onnx/model_int8.onnx", "cls", 0.85),
    "bge": (f"{HF}/Qdrant/bge-small-en-v1.5-onnx-Q/resolve/main", "model_optimized.onnx", "cls", 0.65),
    "local": (None, "model.onnx", "mean", 0.85),  # all-MiniLM-L6-v2, already in the folder given
}
BOOK = "https://raw.githubusercontent.com/GITenberg/The-Chemical-History-of-a-Candle_14474/master/14474-8.txt"
TITLES = ["The flame and its sources", "Brightness and air", "Water from the candle", "Hydrogen and oxygen",
          "Oxygen in the air and the atmosphere", "Carbon, coal gas and breathing", "On platinum"]
ADVERT = """This lecture is part of the degree programmes that our institute offers. Applications open now.
Bachelor in Science and Applications, launched in 2021, with more than 45000 students
https://study.example.org/science
- No limit on seats
- No age limit
- Open to learners around the world from any background
- Contents and interactions are delivered online; all exams in person at centres in your city
Welcome to the course. In this lecture the instructor outlines goals, methods and tools, and gives an overview of the topics.
Our programme has multiple levels, which give students the flexibility to exit with a certificate, a diploma or a degree.
#Science #Lectures #OnlineEducation #Degree"""
QUESTIONS = [  # question, words the right passage holds
    ("What animal does the oil in sperm candles come from?", "spermaceti whale"),
    ("How does melted wax climb up the wick to the flame?", "capillary attraction"),
    ("What did a friend send the lecturer from Japan?", "sort of wax which a kind friend"),
    ("How much does a cubic foot of water weigh?", "almost 1,000"),
    ("Which metal catches fire when thrown on water?", "it is called _potassium_|it is called potassium"),
    ("What happens to a sealed metal container when the water inside freezes?", "one of our bottles burst"),
    ("How much larger does water become when it turns to steam?", "expand into that bulk"),
    ("What makes lime glow almost as bright as the sun?", "glorious lime-light"),
    ("Which black mineral releases oxygen when heated?", "black oxide of manganese"),
    ("What fine powder is blown through a flame on stage to imitate lightning?", "lycopodium"),
    ("Why does a rubber suction toy stay stuck on a table?", "pressure of the atmosphere above"),
    ("Which finely divided metal lights by itself in the air?", "lead pyrophorus"),
    ("What gas is locked inside chalk, shells and corals?", "all shells, all corals"),
    ("What does breathing out do to lime-water?", "to the lime-water but my respiration"),
    ("Which is the heaviest substance known in nature?", "heaviest body in nature"),
    ("What metals are found together with platinum?", "palladium, rhodium"),
    ("How do warm-blooded animals keep warm?", "warm-blooded animals get their warmth"),
    ("How do fish breathe under water?", "respire upon the same principle"),
    ("Which lamp made coal mines safer?", "davy-lamp"),
    ("What is the by-product, similar to sugar, when tallow is turned into stearin?", "glycerin--absolutely a sugar"),
    ("From what in Ireland is paraffin obtained?", "bogs of ireland"),
    ("What does burning zinc look like as it floats away?", "clouds of wool"),
    ("What bright-burning element produces solid particles of smoke?", "phosphorus, which burns with a bright flame"),
    ("What candle was recovered from a sunken ship?", "royal george"),
    # Hindi lecture, English questions: needs a multilingual model.
    ("Why do plants look green?", "क्लोरोफिल"),
    ("What did the monsoon failure of 1877 cause?", "अकाल"),
    ("How do bats find their way in the dark?", "प्रतिध्वनि"),
    ("Why does the moon show only one face to the earth?", "एक ही भाग"),
    ("What was the first use of zero as a number?", "ब्रह्मगुप्त"),
]
HINDI = """आज हम प्रकृति और गणित के कुछ रोचक प्रश्नों पर बात करेंगे और देखेंगे कि उनके उत्तर कैसे मिले। पहला प्रश्न पौधों के बारे में है। पत्तियों में क्लोरोफिल नाम का एक पदार्थ होता है जो लाल और नीले प्रकाश को सोख लेता है और हरे प्रकाश को वापस लौटा देता है। इसीलिए हमारी आँखों को पौधे हरे दिखाई देते हैं। यही पदार्थ सूर्य की ऊर्जा से भोजन बनाने में सहायता करता है। शरद ऋतु में जब यह कम हो जाता है तब पत्तियाँ पीली या लाल दिखने लगती हैं।
अब मौसम की ओर चलते हैं। सन 1877 में मानसून की वर्षा बहुत कम हुई और भारत के बड़े भाग में भयंकर अकाल पड़ा। फसलें सूख गईं और लाखों लोगों को भोजन नहीं मिला। इसके बाद वैज्ञानिकों ने समुद्र के तापमान और वर्षा के बीच संबंध को समझने का प्रयास किया। आज मौसम विभाग उपग्रहों की सहायता से महीनों पहले वर्षा का अनुमान लगाता है।
तीसरा प्रश्न चमगादड़ों का है। चमगादड़ बहुत ऊँची ध्वनि निकालते हैं जिसे मनुष्य नहीं सुन सकता। यह ध्वनि किसी वस्तु से टकराकर लौटती है और उसकी प्रतिध्वनि सुनकर वे जान लेते हैं कि रास्ते में क्या है। इस तरह वे पूरे अंधेरे में भी उड़ सकते हैं और छोटे कीड़ों को पकड़ सकते हैं। पनडुब्बियों में इसी सिद्धांत का उपयोग किया जाता है।
चौथा प्रश्न चंद्रमा के बारे में है। चंद्रमा पृथ्वी का एक चक्कर जितने समय में लगाता है उतने ही समय में वह अपनी धुरी पर भी एक बार घूमता है। इसी कारण हमें हमेशा उसका एक ही भाग दिखाई देता है। दूसरे भाग की पहली तस्वीर एक अंतरिक्ष यान ने सन 1959 में भेजी थी। लोगों ने तब पहली बार देखा कि वह भाग कैसा है।
अंतिम प्रश्न गणित का है। शून्य का चिह्न बहुत पुराना है, परंतु शून्य को एक संख्या मानकर उसके साथ जोड़ और घटाव के नियम सबसे पहले ब्रह्मगुप्त ने सातवीं शताब्दी में लिखे। उनके ग्रंथ से यह विचार अरब देशों तक और फिर यूरोप तक पहुँचा। इसके बिना आज के कंप्यूटर संभव नहीं होते क्योंकि वे केवल शून्य और एक से काम करते हैं।"""


def lectures() -> list[dict]:
    book = urllib.request.urlopen(BOOK, timeout=60).read().decode("latin-1").replace("\r", "")
    book = book[book.index("LECTURE I.", book.index("LECTURE ON PLATINUM") + 20):]
    book = re.sub(r"\[Illustration[^\]]*\]", " ", book)
    parts = re.split(r"\nLECTURE (?:[IV]+\.|ON PLATINUM\.?)", book.split("End of the Project")[0])
    result = [part[len("LECTURE I."):] if i == 0 else part for i, part in enumerate(parts)]
    made = [raw(i, title, " ".join(said.split())) for i, (title, said) in enumerate(zip(TITLES, result, strict=False))]
    return [*made, raw(7, "प्रकृति के पाँच प्रश्न", " ".join(HINDI.split()), "Hindi")]


def raw(i: int, title: str, said: str, language: str = "English") -> dict:
    words, cues = said.split(), []
    for n in range(0, len(words), 8):
        cues.append([n * 400, n * 400 + 3100, " ".join(words[n:n + 8])])
    return {"id": f"lecture{i:04}", "title": f"L{i + 1}: {title}", "channel": "Open College", "upload_date": "2024-01-01",
            "duration": len(words) // 2, "description": ADVERT, "tags": ["science", "lecture"], "chapters": [],
            "comments": [{"id": c, "parent": "root", "author": "@viewer", "text": c} for c in ("Thank you so much for this wonderful and clear lecture, sir", "Who else is watching this one day before the exam",
                                               "The best explanation of this topic I have ever seen on this site", "Please upload the next part as soon as you can")],
            "captions": {"kind": "person", "language": language, "source": "yt-dlp", "cues": cues}}


def surfsense_today(r: dict) -> str:
    """What SurfSense 2.4.0 writes for a pasted link."""
    lines = "\n".join(c[2] for c in r["captions"]["cues"])
    return (f"# {r['title']}\n\n- **Channel:** {r['channel']}\n- **Duration:** {render.length(r['duration'])}\n- **Link:** {render.video_url(r['id'])}\n"
            f"- **Transcript:** {r['captions']['language']}\n\n## Description\n\n{r['description']}\n\n## Transcript\n\n{lines}")


def timestamped(r: dict) -> str:
    lines = "\n".join(f"[{c[0] // 60000:02}:{c[0] // 1000 % 60:02}] {c[2]}" for c in r["captions"]["cues"])
    return f"# {r['title']}\n\n## Description\n\n{r['description']}\n\n## Transcript\n\n{lines}"


def ours(r: dict, shared: set[str]) -> str:
    return render.video_file(r, number=1, playlist="Science lectures", shared=shared)


def ours_repeating_the_title(r: dict, shared: set[str]) -> str:
    made = ours(r, shared)
    head, rest = made.split("\n\n## Video details")[0].split("\n\n", 2)[:2], made.split("\n\n", 2)[2]
    said, _, tail = rest.partition(f"\n\n## {render.COMMENTS_HEADING}")
    blocks = said.split("\n\n")
    grouped = [f"## {r['title']}\n\n" + "\n\n".join(blocks[i:i + 3]) for i in range(0, len(blocks), 3)]
    return "\n\n".join([*head, *grouped]) + f"\n\n## {render.COMMENTS_HEADING}{tail}"


class Search:
    def __init__(self, model: str, folder: Path) -> None:
        url, weights, self.how, self.weight = MODELS[model]
        bge = MODELS["bge"][0]
        self.cutter = Tokenizer.from_file(str(fetch(f"{bge}/tokenizer.json", folder / "bge-tokenizer.json") if url else folder / "tokenizer.json"))
        self.cutter.no_truncation()
        self.cutter.no_padding()
        if url:
            folder = folder / model
            for name in (weights, "tokenizer.json"):
                fetch(f"{url}/{name}", folder / Path(name).name)
        self.tokens = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self.tokens.enable_truncation(512)
        self.tokens.no_padding()
        self.net = onnxruntime.InferenceSession(str(folder / Path(weights).name), providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.net.get_inputs()}
        rules = RecursiveRules(levels=[
            RecursiveLevel(delimiters=["\n#"], include_delim="next"), RecursiveLevel(delimiters=["\n\n"], include_delim="prev"),
            RecursiveLevel(delimiters=["\n"], include_delim="prev"), RecursiveLevel(delimiters=[". ", "! ", "? "], include_delim="prev"),
            RecursiveLevel(whitespace=True), RecursiveLevel()])
        self.chunker = RecursiveChunker(tokenizer=self.cutter, chunk_size=480, rules=rules, min_characters_per_chunk=24)

    def vector(self, words: str) -> np.ndarray:
        ids = np.array([self.tokens.encode(words).ids], dtype=np.int64)
        feed = {"input_ids": ids, "attention_mask": np.ones_like(ids), "token_type_ids": np.zeros_like(ids)}
        hidden = self.net.run(None, {k: v for k, v in feed.items() if k in self.inputs})[0]
        found = hidden[0] if hidden.ndim == 2 else hidden[0, 0] if self.how == "cls" else hidden[0].mean(axis=0)
        return found / np.linalg.norm(found)

    def passages(self, files: list[str]) -> list[str]:
        return [p for f in files for piece in self.chunker.chunk(f) if (p := piece.text.strip())]

    def ranks(self, files: list[str]) -> tuple[list[int | None], int]:
        cut = self.passages(files)
        vectors = np.stack([self.vector(p) for p in cut])
        words = [set(terms(p)) for p in cut]
        found = []
        for question, answer in QUESTIONS:
            asked = set(terms(question))
            meaning = vectors @ self.vector(question)
            share = np.array([len(asked & w) / len(asked) for w in words])
            pool = set(np.argsort(-meaning)[:20]) | {i for i in np.argsort(-share)[:20] if share[i]}
            order = sorted(pool, key=lambda i: -(self.weight * max(0, meaning[i]) + (1 - self.weight) * share[i]))
            wanted = [a.lower() for a in answer.split("|")]
            found.append(next((n for n, i in enumerate(order, 1) if any(a in " ".join(cut[i].lower().split()) for a in wanted)), None))
        return found, len(cut)


def terms(words: str) -> list[str]:
    return re.findall(r"\w+", words.lower())


def fetch(url: str, path: Path) -> Path:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(url, path)
    return path


def main() -> None:
    model = sys.argv[1] if len(sys.argv) > 1 else "granite"
    folder = Path(sys.argv[2] if len(sys.argv) > 2 else "layout-models")
    search, videos = Search(model, folder), lectures()
    shared = text.SharedLines()
    for v in videos:
        shared.add(text.description_lines(v["description"]))
    keys = shared.update()
    files = [ours(v, keys) for v in videos]
    broken = sum(1 for f in files for p in f.strip().split("\n\n") if len(p) > 200 and not any(p in c for c in search.passages([f])))
    layouts = {"a timestamp on every line": [timestamped(v) for v in videos], "SurfSense 2.4.0 today": [surfsense_today(v) for v in videos],
               "yt2md": files, "yt2md, title repeated": [ours_repeating_the_title(v, keys) for v in videos]}
    print(f"Model: {model}. {len(QUESTIONS)} questions, {len(videos)} lectures. yt2md paragraphs cut in two: {broken}\n")
    print(f"| {'Layout':<26} | Passages | First | Top 5 | Hindi top 5 | Mean reciprocal rank |\n|{'-' * 28}|---|---|---|---|---|")
    for name, contents in layouts.items():
        ranks, amount = search.ranks(contents)
        hindi = [r for r, (_, a) in zip(ranks, QUESTIONS, strict=True) if re.search(r"[\u0900-\u097f]", a)]
        print(f"| {name:<26} | {amount} | {sum(r == 1 for r in ranks)} | {sum(bool(r and r <= 5) for r in ranks)} | {sum(bool(r and r <= 5) for r in hindi)} of {len(hindi)} "
              f"| {sum(1 / r for r in ranks if r) / len(ranks):.3f} |")
        print(f"  <!-- ranks: {ranks} -->", file=sys.stderr)
    if broken:
        sys.exit("A paragraph was cut in two.")


if __name__ == "__main__":
    main()
