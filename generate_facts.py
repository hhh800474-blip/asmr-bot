"""
مولّد فيديوهات قناة "لمحة": معلومة سريعة بالعربي (≤ 15 ثانية)
-------------------------------------------------------------
1) يختار مجال بالتناوب (صحة، رياضة، جسم الإنسان، نفس، فضاء، حيوانات...)
2) Gemini يختار موضوع جديد ويكتب معلومة صحيحة وبداية مختلفة كل مرة
3) صوت عربي يتبدل كل مرة: بنت / شاب
4) لقطات فيديو + صور من Pixabay مخلوطة، بزوم وانتقالات ناعمة
5) عنوان أحمر/أصفر + نصوص متزامنة ويا الصوت + لوكو #لمحة ثابت بالزاوية

التشغيل: python generate_facts.py
"""

import asyncio
import json
import os
import random
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFont, features

os.environ["STYLE"] = "calm"   # موسيقى هادئة لهذا النوع
import generate_video as gv   # نستخدم منه: Gemini، Freesound، التحميل، السجل

log = gv.log
BASE = Path(__file__).parent
OUT_ROOT = BASE / "output"
W, H = 1080, 1920

PIXABAY_API_KEY = os.getenv("PIXABAY_API_KEY", "").strip()
MAX_SECONDS = float(os.getenv("MAX_SECONDS", "20"))
LOGO_TEXT = os.getenv("LOGO_TEXT", "#لمحة")
FACTS_MUSIC_VOLUME = float(os.getenv("FACTS_MUSIC_VOLUME", "0.10"))
# الأصوات تتبدل بالترتيب: شاب، بنت، شاب، بنت...
VOICES = [v.strip() for v in os.getenv(
    "FACTS_VOICES", "ar-SA-HamedNeural,ar-SA-ZariyahNeural,ar-AE-HamdanNeural,ar-AE-FatimaNeural"
).split(",") if v.strip()]

# المجالات اللي جابت أعلى مشاهدات بيوتيوب وفيسبوك وتيك توك: تجارب يعيشها الإنسان بجسمه ويومه
# المجال الأقوى بالمنصات الثلاث: القشعريرة، لمس الوجه، القدم من تحت البطانية، المنبه الطبيعي، السقوط عند النوم
# حسب أرقام Metricool (أكتوبر): الأعلى بفيسبوك كلها تجارب غريبة يعيشها الدماغ والنوم
# (السقوط عند النوم 2596، المهام المعلقة 2002، شلل النوم 1900، لمس الوجه 1851، رؤية وجوه بالأشياء 1772)
# نوفمبر: المجال الضيق (تجارب الدماغ والنوم 60%) خلصت أفكاره وصار البوت يعيد مواضيع،
# فوسّعنا المجالات حسب أعلى فيديوات فيسبوك (تحبس نفسك بالموبايل 63K، ذكريات الطفولة 22K،
# الحلم إنك قعدت 21K، الأغنية العالقة 11K، أصوات الأكل 9K، الرجفة بعد الحمام 6K، رفة العين 6K)
WEIGHTED_CATEGORIES = [
    ("إحساسات وحركات يسويها جسمك بدون ما تنتبه (مثل: رفة العين، القشعريرة، الرجفة، الحكة، الغصة، أصوات البطن، التنميل، الفواق)", 30),
    ("خدع الدماغ والذاكرة (مثل: النسيان المفاجئ، ذكريات الطفولة، الأغنية العالقة، الديجافو، الأسماء والوجوه، الانتباه والتركيز)", 20),
    ("النوم والأحلام والاستيقاظ", 15),
    ("عادات الموبايل والشاشات وتأثيرها على جسمك ودماغك (النفس، العين، الرقبة، النوم، التركيز، الإبهام)", 15),
    ("الأكل والشرب وعاداتهم اليومية وتأثيرها على الجسم (الحار، البارد، السكر، الشاي، الماي، الجوع، الشبع)", 10),
    ("علم النفس والسلوك الاجتماعي (الإحراج، التقليد، الإحساس إن الكل يباوعلك، الضحك، العصبية، الخجل)", 10),
]
CATEGORIES = [c for c, _ in WEIGHTED_CATEGORIES]


# ------------------------- منع تكرار المواضيع -------------------------
_AR_STOP = {"ليش", "لماذا", "لما", "من", "في", "على", "عن", "الى", "إلى", "مع", "بس", "حتى", "وانت", "انت",
            "وأنت", "أنت", "احنا", "إحنا", "واحنا", "وإحنا", "هل", "ما", "مو", "لو", "اذا", "إذا", "كل", "شي",
            "تحس", "نحس", "يحس", "تشعر", "نشعر", "فجأة", "فجاة", "يصير", "تصير", "صار", "هذا", "هذه", "اللي",
            "بدون", "شنو", "ليه", "كيف", "يوم", "عند", "بعد", "قبل", "وهو", "وهي", "جسمك", "دماغك", "عقلك"}


def _norm_word(w):
    w = strip_tashkeel(w)
    for a, b in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ة", "ه"), ("ى", "ي"), ("ؤ", "و"), ("ئ", "ي")):
        w = w.replace(a, b)
    w = re.sub(r"[^ء-ي]", "", w)
    for pre in ("وال", "بال", "فال", "كال", "لل", "ال"):
        if w.startswith(pre) and len(w) - len(pre) >= 3:
            w = w[len(pre):]
            break
    if len(w) > 4 and w[0] in "وفبل":
        w = w[1:]
    for suf in ("كم", "نا", "ها", "ك", "ه"):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            w = w[: -len(suf)]
            break
    return w


def topic_words(text):
    words = {_norm_word(w) for w in str(text).split()}
    return {w for w in words if len(w) >= 3 and w not in {_norm_word(s) for s in _AR_STOP}}


def is_repeat(cand, past_texts):
    """يرجّع النص القديم إذا الموضوع الجديد يشبهه (نفس الكلمات الأساسية)"""
    new_sets = [topic_words(cand.get(k, "")) for k in ("title", "intro_say", "topic")]
    new_sets = [s for s in new_sets if s]
    for old in past_texts:
        o = topic_words(old)
        if not o:
            continue
        for n in new_sets:
            shared = n & o
            if len(shared) >= 2 and len(shared) / min(len(n), len(o)) >= 0.5:
                return old
            if len(n) == 1 and n == o:
                return old
    return None


def ai_repeat(cand, past_list):
    """فحص ثاني بـ Gemini: نفس الفكرة بكلمات مختلفة؟ (مثل: تنسى ليش دخلت الغرفة = تنسى شتريد بس تعبر الباب)"""
    if not past_list.strip():
        return None
    new = f"{cand.get('title', '')} | {cand.get('intro_say', '')} | {cand.get('topic', '')}"
    prompt = f"""هذه قائمة فيديوات انعرضت بقناة معلومات قصيرة:
{past_list}

الفيديو الجديد المقترح: {new}

هل الفيديو الجديد يشرح نفس الظاهرة أو نفس الفكرة لأي فيديو بالقائمة، حتى لو بكلمات مختلفة أو لهجة مختلفة؟
أمثلة تكرار: "تنسى ليش دخلت للغرفة" = "تنسى شتريد بس تعبر الباب"، "الاهتزاز الوهمي بجيبك" = "تحس موبايلك يهتز وهو صامت"،
"ما تكدر تنام زين بمكان جديد" = "نومك بمكان جديد يصير خفيف".
مو تكرار: نفس المجال بس ظاهرة مختلفة (مثل "رفة العين" و"الخيوط السودة بالعين").
أرجع JSON فقط: {{"repeat": true/false, "same_as": "عنوان الفيديو القديم أو فارغ"}}"""
    try:
        r = ask_json(prompt)
        if r and r.get("repeat") in (True, "true", "True"):
            return r.get("same_as") or "موضوع قديم"
    except Exception as e:
        log(f"فحص التكرار بـ Gemini فشل، نكمل: {str(e)[:120]}")
    return None


# ------------------------- الخط العربي -------------------------
def find_arabic_font():
    prefs = ["NotoKufiArabic-Bold", "NotoSansArabic-Bold", "NotoNaskhArabic-Bold",
             "Cairo", "Tajawal", "NotoSansArabic", "DejaVuSans-Bold"]
    try:
        out = subprocess.run(["fc-list", ":lang=ar", "file"], capture_output=True, text=True).stdout
        files = [l.split(":")[0].strip() for l in out.splitlines() if l.strip()]
    except Exception:
        files = []
    files += ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
    for p in prefs:
        for f in files:
            if p.lower() in Path(f).name.lower() and Path(f).exists():
                return f
    return files[0] if files else None


FONT_PATH = find_arabic_font()
USE_RAQM = features.check("raqm")


def font(size):
    if USE_RAQM:
        return ImageFont.truetype(FONT_PATH, size, layout_engine=ImageFont.Layout.RAQM)
    return ImageFont.truetype(FONT_PATH, size)


AR_DIGITS = str.maketrans("0123456789%", "٠١٢٣٤٥٦٧٨٩٪")


def latin_font(size):
    for f in ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
              "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"]:
        if Path(f).exists():
            return ImageFont.truetype(f, size)
    return ImageFont.load_default()


def shape(text):
    text = text.translate(AR_DIGITS).replace("#", "")
    text = (text.replace("?", "؟").replace(",", "،").replace(";", "؛")
                .replace('"', "").replace("'", "").replace("!", "").replace(":", " "))
    text = text.rstrip(" .…").replace(".", "،")
    """إذا ما كو raqm نستخدم arabic_reshaper + bidi حتى الحروف تتصل وتنقرا صح"""
    if USE_RAQM:
        return text
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display
        return get_display(arabic_reshaper.reshape(text))
    except Exception:
        return text


def text_kw():
    return {"direction": "rtl", "language": "ar"} if USE_RAQM else {}


def measure(draw, text, f):
    b = draw.textbbox((0, 0), shape(text), font=f, **text_kw())
    return b[2] - b[0], b[3] - b[1], b


def wrap(draw, text, f, max_w):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if measure(draw, t, f)[0] <= max_w or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def draw_box_text(draw, text, f, cy, fg, bg, pad_x=40, pad_y=22, radius=22, stroke=0):
    tw, th, b = measure(draw, text, f)
    x0, y0 = (W - tw) / 2 - pad_x, cy - th / 2 - pad_y
    x1, y1 = (W + tw) / 2 + pad_x, cy + th / 2 + pad_y
    if bg:
        draw.rounded_rectangle([x0, y0, x1, y1], radius=radius, fill=bg)
    draw.text(((W - tw) / 2 - b[0], cy - th / 2 - b[1]), shape(text), font=f, fill=fg,
              stroke_width=stroke, stroke_fill="black", **text_kw())
    return y1


def render_intro(top, main, path):
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    bottom = draw_box_text(d, top, font(74), 1160, "white", (214, 31, 38, 245))
    lines = wrap(d, main, font(92), 920)
    y = bottom + 90
    for line in lines[:2]:
        y = draw_box_text(d, line, font(92), y, (40, 10, 10), (255, 214, 0, 250)) + 85
    img.save(path)


def render_fact(text, path, color=(255, 221, 0)):
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # الجملة كاملة على الشاشة: نصغّر الخط إذا طويلة حتى ما تتجاوز 3 أسطر
    for size in (74, 66, 58):
        f = font(size)
        lines = wrap(d, text, f, 860)
        if len(lines) <= 3:
            break
    y = 1220 - (len(lines) - 1) * 55
    for line in lines:
        tw, th, b = measure(d, line, f)
        d.rounded_rectangle([(W - tw) / 2 - 30, y - th / 2 - 18, (W + tw) / 2 + 30, y + th / 2 + 18],
                            radius=18, fill=(0, 0, 0, 120))
        d.text(((W - tw) / 2 - b[0], y - th / 2 - b[1]), shape(line), font=f, fill=color,
               stroke_width=5, stroke_fill="black", **text_kw())
        y += th + 50
    img.save(path)


def render_logo(path, episode=None):
    """لوكو #لمحة ثابت بالزاوية العليا اليمين (العلامة # بخط لاتيني حتى ما تطلع مربع)
    وتحته رقم الحلقة حتى يحس المشاهد إنها سلسلة يومية تستاهل المتابعة"""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    word = LOGO_TEXT.replace("#", "").strip()
    f, fh = font(58), latin_font(52)
    tw, th, b = measure(d, word, f)
    hb = d.textbbox((0, 0), "#", font=fh)
    hw = hb[2] - hb[0]
    gap = 6
    x1, y0 = W - 50, 250
    inner = tw + (hw + gap if "#" in LOGO_TEXT else 0)
    x0, y1 = x1 - inner - 56, y0 + th + 36
    d.rounded_rectangle([x0, y0, x1, y1], radius=(y1 - y0) // 2, fill=(214, 31, 38, 225))
    cy = (y0 + y1) / 2
    # بالعربي العلامة تجي يمين الكلمة: #لمحة
    if "#" in LOGO_TEXT:
        d.text((x1 - 28 - hw - hb[0], cy - (hb[3] - hb[1]) / 2 - hb[1]), "#", font=fh, fill="white")
    d.text((x0 + 28 - b[0], cy - th / 2 - b[1]), shape(word), font=f, fill="white", **text_kw())
    if episode:
        label = f"رقم {episode}"
        f2 = font(42)
        tw2, th2, b2 = measure(d, label, f2)
        ex1, ey0 = x1, y1 + 14
        ex0, ey1 = ex1 - tw2 - 44, ey0 + th2 + 26
        d.rounded_rectangle([ex0, ey0, ex1, ey1], radius=(ey1 - ey0) // 2, fill=(255, 214, 0, 235))
        d.text((ex0 + 22 - b2[0], (ey0 + ey1) / 2 - th2 / 2 - b2[1]), shape(label), font=f2,
               fill=(40, 10, 10), **text_kw())
    img.save(path)


TASHKEEL = "".join(chr(c) for c in range(0x064B, 0x0653)) + "\u0670"


def strip_tashkeel(t):
    return "".join(ch for ch in t if ch not in TASHKEEL)


SHADDA = "\u0651"


def soften_endings(t):
    """نشيل حركة آخر الكلمة والتنوين (نقرا بالوقف) حتى ما يطلع النطق متكلف مثل: ذِكْرَىً قَدِيمَةً"""
    out = []
    for w in t.split():
        core = w.rstrip("؟?!.،,:؛")
        tail = w[len(core):]
        chars = list(core)
        while chars and chars[-1] in TASHKEEL and chars[-1] != SHADDA:
            chars.pop()
        # السكون والتنوين بنص الكلمة يخلي القارئ الآلي يوگف ويقطّع، فنشيلهن
        chars = [c for c in chars if c not in "\u0652\u064B\u064C\u064D"]
        out.append("".join(chars) + tail)
    return " ".join(out)


def keep_light_tashkeel(orig, reviewed):
    """المراجعة أحياناً تشكّل كل الكلمات فيطلع الكلام متقطع ومتكلف.
    نخلي التشكيل بس على الكلمات اللي كانت مشكّلة من الأصل أو اللي تبدّلت"""
    o_words, r_words = orig.split(), reviewed.split()
    if len(o_words) != len(r_words):
        return reviewed
    out = []
    for o, r in zip(o_words, r_words):
        if strip_tashkeel(o) == strip_tashkeel(r) and o == strip_tashkeel(o):
            out.append(strip_tashkeel(r))
        else:
            out.append(r)
    return " ".join(out)


def review_pronunciation(lines):
    """مراجعة ثانية: Gemini يتأكد إن تشكيل كل كلمة يطابق معناها بالجملة"""
    prompt = f"""هذه جمل سيقرأها قارئ صوت آلي بالعربية:
{json.dumps(lines, ensure_ascii=False)}
راجع كل كلمة يمكن أن تُقرأ بأكثر من طريقة، وتأكد أن تشكيلها يطابق المعنى في الجملة.
إذا وجدت كلمة نادرة أو صعبة النطق، استبدلها بكلمة شائعة بنفس المعنى.
لا تغيّر معنى الجمل ولا تضف كلمات. لا تضع حركات الإعراب ولا التنوين على آخر الكلمات.
أرجع JSON فقط: {{"lines": [نفس عدد الجمل بنفس الترتيب]}}"""
    res = ask_json(prompt)
    fixed = (res or {}).get("lines") if isinstance(res, dict) else None
    if isinstance(fixed, list) and len(fixed) == len(lines) and all(isinstance(x, str) and x.strip() for x in fixed):
        for a, b in zip(lines, fixed):
            if strip_tashkeel(a) != strip_tashkeel(b):
                log(f"تصحيح نطق: {strip_tashkeel(a)} ← {strip_tashkeel(b)}")
        return fixed
    return lines


def ask_json(prompt):
    """Gemini أحياناً يرجع قائمة [ {...} ] بدل كائن {...}. نوحّد الشكل حتى ما يوگف الفيديو"""
    try:
        r = gv.gemini_json(prompt)
    except Exception as e:
        log(f"Gemini فشل ({str(e)[:60]})")
        return None
    if isinstance(r, list):
        r = next((x for x in r if isinstance(x, dict)), None)
    return r if isinstance(r, dict) else None


# ------------------------- السكربت -------------------------
def write_script(history):
    cats = history.setdefault("fact_categories", [])
    # اختيار المجال حسب الأوزان، وما نعيد نفس مجال الفيديو اللي قبله
    pool = [(c, w) for c, w in WEIGHTED_CATEGORIES if not cats or c != cats[-1]] or WEIGHTED_CATEGORIES
    cat = random.choices([c for c, _ in pool], weights=[w for _, w in pool])[0]
    # كل المواضيع من البداية (العناوين + جمل البداية + أسماء المواضيع) حتى ما يتكرر ولا موضوع
    all_topics = history.setdefault("fact_topics", [])
    all_openings = history.setdefault("fact_openings", [])
    all_titles = [t for t in history.get("fact_titles", []) + history.get("titles", []) if isinstance(t, str) and t]
    past_texts = list(dict.fromkeys(all_titles + all_openings + all_topics))
    past_list = "\n".join(f"- {t}" for t in dict.fromkeys(all_titles + all_openings))
    topics = all_topics[-60:]
    openings = all_openings[-12:]
    rejected = []
    recent_why = sum(1 for o in openings[-3:] if o.strip().startswith("لماذا"))
    why_rule = ('- ممنوع هذه المرة تبدأ بـ "لماذا" (تكررت كثيراً). استخدم صيغة ثانية.'
                if recent_why >= 2 else '- "لماذا" مسموحة، لكن لا تجعلها عادة.')
    prompt = f"""أنت كاتب لقناة "لمحة" التي تنشر معلومة سريعة بالعربي في فيديو قصير (من 10 إلى 20 ثانية حسب الحاجة).
المجال هذه المرة: {cat}
اختر موضوعاً محدداً جديداً داخل هذا المجال.

ممنوع منعاً باتاً تكرار أي فكرة انعرضت قبل، حتى لو بكلمات مختلفة أو من زاوية ثانية.
(مثال تكرار ممنوع: "تنسى ليش دخلت للغرفة" و"تنسى شتريد بس تعبر الباب" نفس الفكرة.)
هذه كل الفيديوات اللي انعرضت بالقناة:
{past_list}
{{rejected}}

قواعد الدقة (مهمة جداً):
- معلومات صحيحة ومعروفة علمياً فقط. إذا لم تكن متأكداً فاختر موضوعاً آخر.
- ممنوع ادعاء أن شيئاً يعالج أو يشفي أو يمنع مرضاً. استخدم: يساعد، يدعم، قد، يرتبط بـ.
- لا أرقام مبالغ فيها.

قواعد الوضوح (أهم شي):
- الفيديو لازم يكون مفهوم لأي شخص عادي من أول مرة، بدون مصطلحات علمية صعبة.
- فكرة واحدة فقط، مكتملة: سؤال/بداية ← الجواب المباشر ← سبب أو توضيح بسيط.
- الجملة الثانية لازم تجاوب على البداية بشكل صريح وواضح. لا ألغاز ولا معلومة ناقصة.
- كل جملة لازم تكون مفهومة لو انقرت لوحدها.
- قصير جداً ومباشر: الناس يطلعون أول ما يبدأ الجواب إذا كان طويلاً أو بارداً.
  البناء: سؤال ← جواب واحد قوي يكشف السبب فوراً (جملة واحدة) ← وإذا يستاهل، جملة قصيرة جداً فيها مفاجأة أو تفصيل غريب.
  المجموع 14-24 كلمة فقط.

قواعد الأسلوب:
- البداية مختلفة عن هذه البدايات السابقة: {openings}
- لا تبدأ بـ "هل تعلم".
{why_rule}
  صيغ بديلة قوية: "جسمك يفعل هذا كل يوم..."، "إذا حصل لك هذا..."، "توقف عن..."، "ماذا يحدث لو..."،
  "هذا الإحساس الغريب له اسم"، "الشيء الذي تفعله الآن..."، رقم أو مقارنة مفاجئة.
- اربط المعلومة بحياة الناس اليومية في العراق والعالم العربي عندما يكون ذلك طبيعياً
  (الحر، الشاي، السهر، الصيام، الأكل الثقيل، الهاتف قبل النوم...) حتى يحس المشاهد إنها تخصه.
- العمق: لا تكتفِ بالمعلومة المعروفة. أضف تفصيلاً لا يعرفه أغلب الناس.
- الترابط: الجواب لازم يكمل جملة البداية منطقياً. لا تبدأ الجواب بـ "لأن" إلا إذا البداية سؤال "لماذا".
- الوضوح للمشاهد العراقي: إذا استخدمت كلمة فصحى قليلة الاستعمال باليومي (مثل التنهد، التثاؤب، الرعشة)،
  وضّحها فوراً بكلمات بسيطة، مثل: "تتنهد، يعني تاخذ نفساً عميقاً طويلاً".
- لا تستخدم "هذه الحركة" أو "هذا الشيء" أو "هذا الإحساس" في الجمل اللاحقة: اذكر الاسم صراحة
  (مثال صحيح: "التنهد يتكرر تلقائياً كل خمس دقائق"، مثال ناقص: "تتكرر هذه الحركة كل خمس دقائق").
- الاكتمال: كل جملة مفهومة لوحدها. النصيحة تذكر متى وبعد إيش بالضبط
  (مثال صحيح: "انتظر ساعة بعد الأكل قبل الشاي"، مثال ناقص: "انتظر ساعة واحدة").
- أول جملة هي أهم شي بالفيديو: 75% من الناس يقررون يكملون أو يمررون بأول ثانيتين.
  اجعلها تخاطب المشاهد مباشرة بتجربة عاشها بنفسه أو شي يخصه، مثل:
  "هل شعرت يوماً أنك تسقط وأنت نائم؟"، "لماذا تتثاءب عندما ترى غيرك يتثاءب؟"،
  "توقف عن شرب الماء بهذه الطريقة"، "جسمك يفعل هذا كل ليلة دون أن تشعر".
  ممنوع البدايات العامة الباردة مثل "معلومة عن..." أو "اكتشف العلماء...".
- عربية فصحى سهلة جداً، كلمات يومية. لا تطلب المتابعة ولا الاشتراك.

مثال جيد:
intro_say: "لماذا نشعر بالنعاس بعد الأكل؟"
facts: ["لأن الجسم يرسل دماً أكثر إلى المعدة لهضم الطعام", "فيقل نشاطك قليلاً، خصوصاً بعد وجبة كبيرة"]

أرجع JSON فقط:
- topic: الموضوع بكلمتين
- headline_top: سطر علوي قصير (2-4 كلمات) يشد ويخاطب المشاهد، مثل "حصلت لك؟" أو "جسمك يفعلها" أو "لا تتجاهلها"
- headline_main: الكلمة الأساسية للموضوع (1-3 كلمات)
- intro_say: جملة البداية المنطوقة (4-8 كلمات) بدون تشكيل
- intro_voiced: نفس جملة البداية بالضبط، مع تشكيل الكلمات المحتملة للبس فقط (للقارئ الآلي)
- facts: قائمة من عنصر واحد أو عنصرين: الأول هو الجواب القوي، والثاني (اختياري) مفاجأة قصيرة. كل عنصر فيه:
    say: الجملة (الجواب 7-11 كلمة، المفاجأة 4-8 كلمات) بدون تشكيل، للشاشة
    voiced: نفس الجملة بالضبط، مع تشكيل الكلمات المحتملة للبس فقط
  قواعد النطق (مهمة جداً لأن قارئاً آلياً سيقرأ الكلام):
  - استخدم كلمات شائعة يقولها الناس يومياً. تجنب الكلمات النادرة والمثنى المضاف الصعب.
    مثال: "نصفي الدماغ" أو "جزأين من الدماغ" بدل "فصي دماغك".
  - شكّل الكلمة التي تُقرأ بأكثر من طريقة حسب معناها، مثل: مُرَكَّبات (مواد) وليس مَرْكَبات (سيارات)،
    فَيُسَجِّل، عِلْم/عَلَم، يُحَسِّن/يَحْسُن.
  - لا تضع حركات الإعراب ولا التنوين على آخر الكلمات، حتى يكون النطق طبيعياً وليس متكلفاً.
- clarity_score: من 1 إلى 10، كم يفهمها شخص عادي من أول مرة (كن صارماً)
- pixabay_queries: قائمة من 3 عبارات بحث إنجليزية (2-3 كلمات) لتصوير فيديو حقيقي يوضح المعلومة بالضبط.
  الأولى أقوى لقطة افتتاحية تشد النظر وتطابق السؤال حرفياً (مثال: معلومة عن الرمش = "eye blinking", "eye close up", "eyes").
  أشياء حقيقية تُصوَّر بالكاميرا فقط، لا رسوم ولا خيال علمي.
- title: عنوان باللهجة العراقية البسيطة يثير الفضول، أقل من 60 حرف، مع إيموجي واحد.
  الأفضل يبدأ بـ "ليش..." (مثل: "ليش تحس إنك عشت اللحظة قبل؟ 🤯"، "ليش جسمك يرجف قبل ما تنام؟ 😴").
  إذا ما يناسب "ليش"، استخدم صيغة عراقية ثانية مثل "شنو يصير لو..." أو "صار وياك هيج؟". لا تستخدم "لماذا" بالعنوان
- description: جملة واحدة
- comment_question: سؤال قصير جداً يخص تجربة المشاهد مع هذا الموضوع حتى يعلّق، مثل "حصلت معك اليوم؟" أو "منو بيكم يسوي هيج؟" (بالعامية العراقية، أقل من 8 كلمات)
- hashtags: 4 هاشتاغات عربية"""
    res = None
    fallback = None
    for attempt in range(5):
        rej = ("\nوهذه أفكار اقترحتها هسه وطلعت مكررة، لا تقترحها ولا تقترح شي يشبهها:\n"
               + "\n".join(f"- {t}" for t in rejected)) if rejected else ""
        cand = ask_json(prompt.replace("{rejected}", rej))
        if not cand or not cand.get("facts") or not cand.get("intro_say"):
            continue
        facts = []
        for f in cand["facts"][:2]:
            say = f.get("say") if isinstance(f, dict) else str(f)
            voiced = (f.get("voiced") if isinstance(f, dict) else None) or say
            if say:
                say = strip_tashkeel(say)
                # الشاشة = نفس الكلام (بدون تشكيل)، والصوت يقرا النسخة المشكّلة حتى ينطق صح
                facts.append({"say": say, "screen": say, "voiced": voiced})
        intro = strip_tashkeel(cand["intro_say"]).strip()
        if facts and not intro.startswith(("لماذا", "ليش", "لم ")):
            for key in ("say", "screen", "voiced"):
                t = facts[0][key]
                for pre in ("لأنَّ ", "لِأَنَّ ", "لأن ", "لان "):
                    if t.startswith(pre):
                        facts[0][key] = t[len(pre):]
                        break
        cand["facts"] = facts
        words = len(cand["intro_say"].split()) + sum(len(f["say"].split()) for f in facts)
        score = float(cand.get("clarity_score", 0) or 0)
        log(f"محاولة {attempt + 1}: كلمات={words} وضوح={score}")
        old = is_repeat(cand, past_texts) or ai_repeat(cand, past_list)
        if old:
            log(f"الموضوع '{cand.get('title') or cand.get('topic')}' يشبه موضوع قديم '{old}'، نطلب غيره")
            rejected.append(cand.get("title") or cand.get("intro_say") or cand.get("topic"))
            fallback = fallback or (cand if len(facts) >= 1 else None)
            continue
        if len(facts) >= 1 and words <= 26 and score >= 8:
            res = cand
            break
        res = res or (cand if len(facts) >= 1 else None)
    if not res and fallback:
        log("⚠️ كل المحاولات طلعت مشابهة لمواضيع قديمة، نستخدم أقرب وحدة")
        res = fallback
    if not res:
        raise RuntimeError("Gemini ما رجّع سكربت")
    res["facts"] = [f for f in res["facts"] if f.get("say") and f.get("screen")][:3]
    if not res["facts"]:
        raise RuntimeError("السكربت ناقص")
    res["intro_say"] = strip_tashkeel(res["intro_say"])
    res.setdefault("topic", cat)
    res.setdefault("headline_top", "معلومة سريعة")
    res.setdefault("headline_main", res["topic"])
    qs = res.get("pixabay_queries") or [res.get("pixabay_query") or "nature"]
    res["pixabay_queries"] = [q for q in qs if isinstance(q, str) and q.strip()][:3] or ["nature"]
    res.setdefault("title", f"{res['topic']} ✨")
    res.setdefault("description", res["intro_say"])
    tags = [t if t.startswith("#") else "#" + t.replace(" ", "_") for t in res.get("hashtags", [])][:4]
    res["hashtags"] = [LOGO_TEXT] + [t for t in tags if t != LOGO_TEXT]
    res["category"] = cat
    log(f"المجال: {cat} | الموضوع: {res['topic']} | البداية: {res['intro_say']}")
    return res


# ------------------------- الصوت -------------------------
def duration(p):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", str(p)], capture_output=True, text=True)
    return float(out.stdout.strip() or 0)


def pick_voice(history):
    i = history.get("voice_counter", [0])
    i = i[0] if isinstance(i, list) and i else 0
    history["voice_counter"] = [i + 1]
    return VOICES[i % len(VOICES)]


GEMINI_TTS_MODELS = [m for m in [os.getenv("GEMINI_TTS_MODEL", "").strip(),
                                  "gemini-3.1-flash-tts-preview", "gemini-2.5-flash-preview-tts"] if m]
FEMALE_EDGE = ("Zariyah", "Fatima", "Amany", "Salma", "Laila", "Mouna", "Iman", "Noura", "Sana", "Rana")
GEMINI_MALE = ["Charon", "Orus", "Fenrir", "Puck"]
GEMINI_FEMALE = ["Kore", "Leda", "Aoede", "Zephyr"]


def edge_speak(text, voice, mp3, tries=2):
    """Edge-TTS (مايكروسوفت). صار يرد 403 كثير من سيرفرات GitHub، فنجربه مرتين بس"""
    import time
    try:
        import edge_tts
    except ImportError:
        return False
    for k in range(tries):
        try:
            asyncio.run(edge_tts.Communicate(text, voice, rate="+12%").save(str(mp3)))
            if Path(mp3).exists() and Path(mp3).stat().st_size > 1000:
                return True
        except Exception as e:
            log(f"Edge-TTS تعثر بالمحاولة {k + 1} ({str(e)[:60]})")
        time.sleep(min(30, 4 * (k + 1)))   # ننتظر أطول كل مرة: 4، 8، 12... ثانية
    return False


def gemini_tts(text, voice_name, out_wav):
    """صوت Gemini: جودة عالية وطبيعي، ويستخدم نفس مفتاح Gemini"""
    import base64
    key = gv.GEMINI_API_KEY
    if not key:
        return False
    prompt = ("Read the following Arabic text aloud in clear, natural, lively Modern Standard Arabic, "
              "like a short social media narrator, with a brief pause between sentences:\n\n" + text)
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseModalities": ["AUDIO"],
                                 "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice_name}}}}}
    for model in GEMINI_TTS_MODELS:
        try:
            r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                              json=body, timeout=120, headers={"x-goog-api-key": key})
            if r.status_code != 200:
                log(f"Gemini TTS {model}: {r.status_code} {r.text[:80]}")
                continue
            part = r.json()["candidates"][0]["content"]["parts"][0]["inlineData"]
            pcm = Path(out_wav).with_suffix(".pcm")
            pcm.write_bytes(base64.b64decode(part["data"]))
            rate = 24000
            for bit in part.get("mimeType", "").split(";"):
                if bit.strip().startswith("rate="):
                    rate = int(bit.split("=")[1])
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "s16le", "-ar", str(rate), "-ac", "1",
                            "-i", str(pcm), str(out_wav)], check=True)
            log(f"صوت Gemini ({model}, {voice_name})")
            return True
        except Exception as e:
            log(f"Gemini TTS {model} فشل ({str(e)[:80]})")
    return False


def silences(path):
    out = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-af",
                          "silencedetect=noise=-38dB:d=0.18", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    res, start = [], None
    for line in out.splitlines():
        if "silence_start:" in line:
            start = float(line.split("silence_start:")[1].split()[0])
        elif "silence_end:" in line and start is not None:
            end = float(line.split("silence_end:")[1].split("|")[0])
            res.append((start + end) / 2)
            start = None
    return res


def line_bounds(wav, lines):
    """حدود كل جملة بملف صوت واحد: تقدير حسب طول الجملة، ونلصقه بأقرب سكتة"""
    total = duration(wav)
    weights = [max(1, len(strip_tashkeel(l))) for l in lines]
    cuts, acc = [], 0
    for w in weights[:-1]:
        acc += w
        cuts.append(total * acc / sum(weights))
    gaps = silences(wav)
    fixed = []
    for c in cuts:
        near = [g for g in gaps if abs(g - c) <= 1.2 and (not fixed or g > fixed[-1] + 0.3)]
        fixed.append(min(near, key=lambda g: abs(g - c)) if near else c)
    return [0.0] + fixed + [total]


def single_voice(wav, lines, workdir, engine_label):
    """الصوت كله قطعة وحدة بدون تقطيع (مثل ما قراه القارئ بالضبط).
    نقسم بس توقيت النص على الشاشة، مو الصوت نفسه، حتى ما ينقص حرف أو تطلع وقفات غريبة"""
    trimmed = workdir / "voice_trim.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), "-af",
                    "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.02,"
                    "areverse,silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.05,areverse",
                    "-ar", "44100", "-ac", "2", str(trimmed)], check=True)
    bounds = line_bounds(trimmed, lines)
    total = bounds[-1] + 0.3
    tempo = min(1.15, max(1.0, total / (MAX_SECONDS - 0.2)))
    out = workdir / "voice.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(trimmed), "-af",
                    f"atempo={tempo:.3f},apad=pad_dur=0.3", "-ar", "44100", "-ac", "2", str(out)], check=True)
    durs = [(b - a) / tempo for a, b in zip(bounds, bounds[1:])]
    durs[-1] = duration(out) - sum(durs[:-1])
    log(f"الصوت: {engine_label} (قطعة وحدة) | {sum(durs):.1f} ثانية | سرعة {tempo:.2f}")
    return out, durs


def split_by_lines(wav, lines, workdir):
    """(قديمة) نقسم ملف الصوت الواحد على الجمل"""
    bounds = line_bounds(wav, lines)
    parts = []
    for i in range(len(lines)):
        p = workdir / f"line{i}.mp3"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), "-ss", f"{bounds[i]:.3f}",
                        "-to", f"{bounds[i + 1]:.3f}", str(p)], check=True)
        parts.append(p)
    return parts


def gtts_speak(text, mp3):
    from gtts import gTTS
    gTTS(strip_tashkeel(text), lang="ar").save(str(mp3))


def tts_lines(lines, voice, workdir):
    """الترتيب: Edge (مايكروسوفت) ← Gemini ← Google الاحتياطي"""
    raw = []
    engine = "edge"
    # بس قارئ مايكروسوفت. إذا رفض بعد كل المحاولات، الفيديو ما ينصنع وما ينشر شي
    # (أحسن من فيديو صوته مقطّع). EDGE_ONLY=0 يرجّع Gemini وGoogle كاحتياط
    edge_only = os.getenv("EDGE_ONLY", "1").strip() != "0"
    edge_ok = True
    for i, text in enumerate(lines):
        mp3 = workdir / f"line{i}.mp3"
        if not edge_speak(text, voice, mp3, tries=6 if edge_only else (2 if i == 0 else 3)):
            edge_ok = False
            break
        raw.append(mp3)
    if not edge_ok and edge_only:
        raise RuntimeError("قارئ مايكروسوفت رفض بعد 6 محاولات، ما نصنع فيديو هالمرة حتى ما ينشر صوت سيء")
    if not edge_ok:
        if raw:
            log("Edge وقف بنص الفيديو، نعيد الصوت كله بـ Gemini حتى ما تختلط الأصوات")
        raw = []
        female = any(n in voice for n in FEMALE_EDGE)
        pool = GEMINI_FEMALE if female else GEMINI_MALE
        gvoice = pool[sum(map(ord, voice)) % len(pool)]
        full = workdir / "gemini_full.wav"
        # Gemini يقرا العربي بدون تشكيل أحسن، والتشكيل يخليه يوگف على الحروف
        if gemini_tts("\n".join(strip_tashkeel(l) for l in lines), gvoice, full):
            return single_voice(full, lines, workdir, f"gemini:{gvoice}")
        else:
            engine = "gtts"
            for i, text in enumerate(lines):
                mp3 = workdir / f"line{i}.mp3"
                gtts_speak(text, mp3)
                raw.append(mp3)
            log("استخدمنا صوت Google الاحتياطي")
    voice = f"{engine}:{voice}"
    gaps = [0.12] * (len(lines) - 1) + [0.3]
    total = sum(duration(m) for m in raw) + sum(gaps)
    # إذا أطول من الحد نسرّعه شوية (لحد 20%)
    tempo = min(1.15, max(1.0, total / (MAX_SECONDS - 0.2)))
    wavs, durs = [], []
    for i, mp3 in enumerate(raw):
        wav = workdir / f"line{i}.wav"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp3), "-af",
                        f"silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.02,"
                        f"areverse,silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.05,areverse,"
                        f"atempo={tempo:.3f},apad=pad_dur={gaps[i]}", "-ar", "44100", "-ac", "2",
                        str(wav)], check=True)
        wavs.append(wav)
        durs.append(duration(wav))
    lst = workdir / "voice_list.txt"
    lst.write_text("".join(f"file '{w.name}'\n" for w in wavs), encoding="utf-8")
    out = workdir / "voice.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
                    "-i", str(lst), "-c", "copy", str(out)], check=True, cwd=workdir)
    log(f"الصوت: {voice} | {sum(durs):.1f} ثانية | سرعة {tempo:.2f}")
    return out, durs


# ------------------------- اللقطات (فيديو + صور) -------------------------
# أي شي مو تصوير حقيقي نرفضه: رسوم، 3D، خيال علمي، فن رقمي...
ART = {"3d", "render", "rendering", "illustration", "cartoon", "anime", "drawing", "fantasy",
       "digital", "surreal", "sci-fi", "scifi", "ufo", "alien", "aliens", "artificial",
       "ai", "generated", "manipulation", "painting", "art", "artwork", "graphic", "vector",
       "animation", "animated", "cgi", "futuristic", "mystical", "magic", "dream", "abstract",
       "background", "wallpaper", "pattern", "texture", "model", "avatar", "character"}
# محتوى غير لائق: نرفضه دائماً حتى لو الموضوع عن الجلد أو الجسم
NSFW = {"erotic", "eroticism", "erotica", "sexy", "sex", "sensual", "seductive", "seduction",
        "nude", "naked", "nudity", "topless", "bikini", "lingerie", "underwear", "bra",
        "swimsuit", "swimwear", "lust", "intimate", "intimacy", "boudoir", "hot", "kiss",
        "kissing", "bed", "bedroom", "couple", "lovers", "romance", "romantic", "act", "partial"}
STOP = {"the", "and", "with", "close", "closeup", "up", "of", "in", "on", "a", "an", "slow", "motion"}


def tag_words(tags):
    return {w for t in tags.lower().split(",") for w in t.strip().split()}


SCENERY = {"sky", "clouds", "cloud", "sea", "ocean", "beach", "landscape", "mountain", "mountains",
           "sunset", "sunrise", "horizon", "lake", "panorama", "scenery", "nature", "canyon", "desert",
           "valley", "hill", "hills", "cliff", "rock", "rocks", "forest", "river", "waterfall", "field"}


def score(h, words):
    """كم كلمة من البحث موجودة بالوسوم. الصفر يعني مو مناسب، و-1 يعني رسوم/مو حقيقي"""
    tw = tag_words(h.get("tags", ""))
    if tw & ART or tw & NSFW:
        return -1
    # لقطات سما وبحر وجبال "حشوة" ما تخص الموضوع، نرفضها إلا إذا البحث نفسه عن الطبيعة
    if len(tw & SCENERY) >= 2 and not (set(words) & SCENERY):
        return -1
    return len(set(words) & tw)


def pixabay_videos(query, used):
    r = requests.get("https://pixabay.com/api/videos/", timeout=30, params={
        "key": PIXABAY_API_KEY, "q": query, "per_page": 60, "safesearch": "true",
        "video_type": "film"})            # film = تصوير حقيقي فقط (مو أنيميشن)
    r.raise_for_status()
    return [h for h in r.json().get("hits", [])
            if f"pb{h['id']}" not in used and h.get("duration", 0) >= 4]


def pixabay_images(query, used):
    r = requests.get("https://pixabay.com/api/", timeout=30, params={
        "key": PIXABAY_API_KEY, "q": query, "image_type": "photo", "per_page": 80,
        "safesearch": "true"})
    r.raise_for_status()
    return [h for h in r.json().get("hits", []) if f"img{h['id']}" not in used]


def best(hits, words, k):
    """نرتب حسب التطابق ونختار من الأفضل (مع شوية تنويع)"""
    scored = [(score(h, words), random.random(), h) for h in hits]
    scored = [x for x in scored if x[0] > 0]
    scored.sort(key=lambda x: (-x[0], x[1]))
    top = scored[0][0] if scored else 0
    good = [x[2] for x in scored if x[0] >= top][:max(k * 3, 6)]
    random.shuffle(good)
    if len(good) < k:                       # إذا قليلة نكمل بالأقل تطابق (بس مو صفر)
        good += [x[2] for x in scored if 0 < x[0] < top][:k * 2]
    return good


def download_retry(url, path, tries=4):
    """Pixabay أحياناً يرجع 429 (طلبات كثيرة). ننتظر ونعيد بدل ما يفشل الفيديو كله"""
    import time
    for k in range(tries):
        try:
            return gv.download(url, path)
        except requests.HTTPError as e:
            code = e.response.status_code if e.response is not None else 0
            if code in (429, 500, 502, 503) and k < tries - 1:
                wait = 5 * (2 ** k)
                log(f"Pixabay رد {code}، ننتظر {wait} ثانية ونعيد")
                time.sleep(wait)
                continue
            raise
        except requests.RequestException:
            if k < tries - 1:
                time.sleep(5)
                continue
            raise


def get_media(queries, history, workdir, n=3):
    if not PIXABAY_API_KEY:
        raise RuntimeError("PIXABAY_API_KEY مفقود")
    if isinstance(queries, str):
        queries = [queries]
    used = set(map(str, history.setdefault("pexels_ids", [])))
    vids, imgs, seen = [], [], set()
    for q in queries:
        words = [w.lower() for w in q.split() if len(w) > 2 and w.lower() not in STOP] or [q.lower()]
        for h in best(pixabay_videos(q, used), words, n):
            if ("v", h["id"]) not in seen:
                seen.add(("v", h["id"])); vids.append(h)
        for h in best(pixabay_images(q, used), words, n):
            if ("i", h["id"]) not in seen:
                seen.add(("i", h["id"])); imgs.append(h)
        if len(vids) >= 2 and len(imgs) >= 2:
            break
    log(f"لقيت: {len(vids)} فيديو حقيقي، {len(imgs)} صورة")
    # البداية لازم تكون فيديو حقيقي متحرك حتى تشد النظر، وبعدها نخلط
    order = ("video", "image", "video", "video") if len(vids) >= 3 else ("video", "image", "video", "image")
    order = list(order[:n]) + ["video", "image"] * n      # احتياط إذا فشل تحميل لقطة

    media, authors = [], []
    for kind in order:
        if len(media) == n:
            break
        src = vids if kind == "video" else imgs
        if not src:
            src = imgs if kind == "video" else vids
            kind = "image" if kind == "video" else "video"
        if not src:
            break
        h = src.pop(0)
        i = len(media)
        try:
            if kind == "video":
                files = [f for f in h["videos"].values() if f.get("url")]
                vert = [f for f in files if f["height"] > f["width"]]
                f = max(vert or files, key=lambda f: f["width"] * f["height"]
                        if f["width"] * f["height"] <= 1920 * 1920 else 0)
                p = workdir / f"m{i}.mp4"
                download_retry(f["url"], p)
                history["pexels_ids"].append(f"pb{h['id']}")
            else:
                p = workdir / f"m{i}.jpg"
                url = h.get("largeImageURL") or h.get("webformatURL")
                try:
                    download_retry(url, p)
                except Exception:
                    download_retry(h["webformatURL"], p)      # نسخة أصغر إذا الكبيرة رفضت
                history["pexels_ids"].append(f"img{h['id']}")
        except Exception as e:
            log(f"تخطينا لقطة ما تحملت ({str(e)[:80]})")
            continue
        media.append((kind, p))
        authors.append(h["user"])
        log(f"لقطة {i + 1} ({kind}): {h.get('tags')}")
    if not media:
        raise RuntimeError(f"ما گدرنا نحمّل أي لقطة لـ {queries}")
    while len(media) < n:
        media.append(media[len(media) % len(media)])
    return media, ", ".join(dict.fromkeys(authors))


# ------------------------- التركيب -------------------------
def visible_start(path):
    """كثير من لقطات Pixabay تبدي بشاشة سودة أو تظهر تدريجياً (fade in).
    نقيس إضاءة أول 4 ثواني ونبدي من أول لحظة توصل لإضاءتها الطبيعية"""
    try:
        out = subprocess.run(["ffmpeg", "-hide_banner", "-t", "4", "-i", str(path), "-an", "-vf",
                              "fps=10,signalstats,metadata=print:key=lavfi.signalstats.YAVG",
                              "-f", "null", "-"], capture_output=True, text=True).stderr
        vals = [float(l.split("=")[-1]) for l in out.splitlines() if "YAVG=" in l]
        if not vals:
            return 0.3
        normal = sorted(vals)[len(vals) // 2]          # الإضاءة الطبيعية للقطة
        for k, v in enumerate(vals):
            if v >= max(18, 0.8 * normal):
                return round(max(0.3, k / 10 + 0.1), 2)
        return 0.3
    except Exception:
        return 0.5


def build(media, voice, durs, overlays, logo, music, out):
    D = sum(durs)
    n = len(media)
    X = 0.4
    L = D / n + X * (n - 1) / n
    frames = int(L * 30) + 1

    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    for kind, p in media:
        cmd += (["-stream_loop", "-1", "-i", str(p)] if kind == "video" else ["-i", str(p)])
    for ov, _, _ in overlays:
        cmd += ["-i", str(ov)]
    li = n + len(overlays)
    cmd += ["-i", str(logo), "-i", str(voice)]
    vi = li + 1
    if music:
        cmd += ["-stream_loop", "-1", "-i", str(music)]

    look = "eq=brightness=-0.03:contrast=1.06:saturation=1.15"
    parts = []
    for i, (kind, p) in enumerate(media):
        if kind == "video":
            # أول لقطة: زوم سريع لداخل بأول ثانية حتى تشد العين
            punch = (f",zoompan=z='if(lt(on,30),1.18-0.18*on/30,1)':x='iw/2-(iw/zoom/2)'"
                     f":y='ih/2-(ih/zoom/2)':d=1:s={W}x{H}:fps=30") if i == 0 else ""
            st = visible_start(p)
            parts.append(
                f"[{i}:v]trim=start={st:.2f}:duration={L:.3f},setpts=PTS-STARTPTS,"
                f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps=30"
                f"{punch},{look},setsar=1[i{i}]")
        else:
            z = random.choice([f"1+0.14*on/{frames}", f"1.14-0.14*on/{frames}"])
            parts.append(
                f"[{i}:v]scale=1620:2880:force_original_aspect_ratio=increase,crop=1620:2880,"
                f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={W}x{H}:fps=30,"
                f"{look},trim=duration={L:.3f},setpts=PTS-STARTPTS,setsar=1[i{i}]")
    cur = "[i0]"
    for k in range(1, n):
        parts.append(f"{cur}[i{k}]xfade=transition=fade:duration={X}:offset={k * (L - X):.3f}[x{k}]")
        cur = f"[x{k}]"
    for j, (_, a, b) in enumerate(overlays):
        parts.append(f"{cur}[{n + j}:v]overlay=0:0:enable='between(t,{a:.2f},{b:.2f})'[o{j}]")
        cur = f"[o{j}]"
    parts.append(f"{cur}[{li}:v]overlay=0:0,format=yuv420p[v]")

    fmt = "aformat=sample_rates=44100:channel_layouts=stereo"
    parts.append(f"[{vi}:a]{fmt},volume=1.25[vo]")
    if music:
        parts.append(f"[{vi + 1}:a]{fmt},volume={FACTS_MUSIC_VOLUME},afade=t=out:st={max(0, D - 1):.2f}:d=1[mu]")
        parts.append("[vo][mu]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11[a]")
    else:
        parts.append("[vo]loudnorm=I=-14:TP=-1.5:LRA=11[a]")

    cmd += ["-filter_complex", ";".join(parts), "-map", "[v]", "-map", "[a]", "-t", f"{D:.2f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)]
    subprocess.run(cmd, check=True)
    log(f"الفيديو جاهز: {out} ({D:.1f} ثانية)")


# ------------------------- التشغيل الرئيسي -------------------------
def main():
    log(f"الخط: {FONT_PATH} | raqm={USE_RAQM}")
    history = gv.load_history()
    workdir = OUT_ROOT / datetime.now().strftime("%Y%m%d_%H%M%S")
    workdir.mkdir(parents=True, exist_ok=True)

    script = write_script(history)
    voice_name = pick_voice(history)
    lines = ([script.get("intro_voiced") or script["intro_say"]]
             + [f.get("voiced") or f["say"] for f in script["facts"]])
    reviewed = review_pronunciation(lines)
    lines = [soften_endings(keep_light_tashkeel(a, b)) for a, b in zip(lines, reviewed)]
    # إذا المراجعة بدّلت كلمة صعبة، نخلي نص الشاشة نفس الكلام المنطوق
    script["intro_say"] = strip_tashkeel(lines[0])
    for f, l in zip(script["facts"], lines[1:]):
        f["say"] = f["screen"] = strip_tashkeel(l)
    log("النص المنطوق: " + " | ".join(lines))
    voice, durs = tts_lines(lines, voice_name, workdir)

    # كل نص يطلع بنفس وقت جملته بالصوت
    overlays = []
    p = workdir / "ov_intro.png"
    render_intro(script["headline_top"], script["headline_main"], p)
    overlays.append((p, 0, durs[0]))
    t = durs[0]
    for i, f in enumerate(script["facts"]):
        p = workdir / f"ov_fact{i}.png"
        render_fact(f["screen"], p)
        overlays.append((p, t, t + durs[i + 1]))
        t += durs[i + 1]
    logo = workdir / "logo.png"
    ep = history.get("episode_counter")
    ep = ep[0] if isinstance(ep, list) and ep else len(history.get("fact_topics", [])) + 1
    history["episode_counter"] = [ep + 1]
    script["episode"] = ep
    render_logo(logo, ep)

    n_shots = 3 if sum(durs) <= 15 else 4      # الفيديو الأطول ياخذ لقطة زيادة حتى ما يمل
    media, author = get_media(script["pixabay_queries"], history, workdir, n=n_shots)
    try:
        music, music_credit = gv.get_music(history, workdir) if gv.MUSIC_ENABLED else (None, None)
    except Exception as e:
        log(f"نكمل بدون موسيقى ({str(e)[:60]})")      # الموسيقى إضافة، ما نوگف الفيديو بسببها
        music, music_credit = None, None
    video = workdir / "video.mp4"
    build(media, voice, durs, overlays, logo, music, video)

    # نسخة تيك توك: أقصر (السؤال + الجواب بس) لأن جمهور تيك توك يمرر بسرعة
    # (إحصاءات تيك توك: متوسط المشاهدة 3.8 ثانية، و7% بس يكملون الفيديو)
    tiktok = workdir / "video_tiktok.mp4"
    try:
        if len(durs) > 2:
            k = 2
            short_voice = workdir / "voice_short.wav"
            cut = sum(durs[:k])
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(voice), "-t", f"{cut:.2f}",
                            "-af", f"afade=t=out:st={max(0, cut - 0.15):.2f}:d=0.15", str(short_voice)], check=True)
            build(media[:2] if len(media) >= 2 else media, short_voice, durs[:k], overlays[:k],
                  logo, music, tiktok)
            log("نسخة تيك توك القصيرة جاهزة")
        else:
            shutil.copy(video, tiktok)
            log("الفيديو أصلاً قصير، نسخة تيك توك = نفس الفيديو")
    except Exception as e:
        log(f"نسخة تيك توك فشلت ({str(e)[:60]})، نستخدم الفيديو العادي")
        shutil.copy(video, tiktok)

    credits = f"\n\nلقطات: {author} (Pixabay)"
    if music_credit:
        credits += f"\nموسيقى: {music_credit['author']} (Freesound)"
    credits += "\nالصوت مولّد بالذكاء الاصطناعي. معلومات عامة وليست نصيحة طبية."
    meta = {
        "title": script["title"][:100],
        "description": (script["description"] + "\n\n👇 " + (script.get("comment_question")
                        or "ما المعلومة التي تريد أن نشرحها في الفيديو القادم؟") + "\n\n"
                        + " ".join(script["hashtags"]) + credits),
        "hashtags": script["hashtags"],
        "video_file": str(video),
        "video_tiktok": str(tiktok),
        "ai_voice": True,
        "ai_generated": True,
        "topic": script["topic"],
        "voice": voice_name,
        "created_at": datetime.now().isoformat(),
    }
    (workdir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    for f in workdir.iterdir():
        if f.name not in ("video.mp4", "video_tiktok.mp4", "meta.json"):
            f.unlink()

    history["fact_categories"].append(script["category"])
    history["fact_topics"].append(script["topic"])
    history["fact_openings"].append(script["intro_say"])
    history.setdefault("titles", []).append(script["title"])
    history.setdefault("fact_titles", []).append(script["title"])
    gv.save_history(history)
    log("✅ خلصنا")
    return meta


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log(f"❌ فشل: {e}")
        sys.exit(1)
