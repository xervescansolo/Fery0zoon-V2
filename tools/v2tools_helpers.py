# --- helpers for generated tool commands (real logic) ---
def parse_numbers(text):
    out = []
    for part in re.split(r"[,\s]+", text.strip()):
        try:
            out.append(float(part))
        except Exception:
            pass
    return out

def stat_mean(v): return statistics.mean(v)
def stat_median(v): return statistics.median(v)
def stat_mode(v): return statistics.mode(v)
def stat_range(v): return max(v) - min(v)
def stat_variance(v): return statistics.pvariance(v)
def stat_stdev(v): return statistics.pstdev(v)
def stat_sum(v): return sum(v)
def stat_product(v): return math.prod(v)
def stat_minimum(v): return min(v)
def stat_maximum(v): return max(v)
def stat_count(v): return len(v)
def _q(v, p):
    s = sorted(v); i = min(len(s) - 1, max(0, int(p * len(s))))
    return s[i]
def stat_q1(v): return _q(v, 0.25)
def stat_q3(v): return _q(v, 0.75)
def stat_iqr(v): return _q(v, 0.75) - _q(v, 0.25)
def stat_geometric_mean(v):
    return statistics.geometric_mean([abs(x) for x in v if x])

MORSE = {c: m for c, m in zip("abcdefghijklmnopqrstuvwxyz0123456789",
 ". - -... -.-. -.. . ..-. --. .... .. .--- -.- .-.. -- -. --- .--. --.- .-. ... - ..- ...- .-- -..- -.-- --.. ----- .---- ..--- ...-- ....- ..... -.... --... ---.. ----.".split())}
def transform_upper(t): return t.upper()
def transform_lower(t): return t.lower()
def transform_title(t): return t.title()
def transform_capitalize(t): return t.capitalize()
def transform_reverse(t): return t[::-1]
def transform_swapcase(t): return t.swapcase()
def transform_slugify(t): return re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")
def transform_snake_case(t): return re.sub(r"[^a-z0-9]+", "_", t.lower()).strip("_")
def transform_camel_case(t):
    p = re.split(r"[^a-zA-Z0-9]+", t.strip())
    return p[0].lower() + "".join(x.title() for x in p[1:]) if p else ""
def transform_pascal_case(t):
    return "".join(x.title() for x in re.split(r"[^a-zA-Z0-9]+", t.strip()) if x)
def transform_kebab_case(t): return transform_slugify(t)
def transform_rot13(t):
    return t.translate(str.maketrans(
        "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ",
        "nopqrstuvwxyzabcdefghijklmNOPQRSTUVWXYZABCDEFGHIJKLM"))
def transform_trim(t): return " ".join(t.split())
def transform_leet(t):
    return t.translate(str.maketrans("aeiostAEIOST", "431057431057"))
def transform_clap(t): return " 👏 ".join(t.split())
def transform_spongebob(t):
    return "".join(c.upper() if i % 2 else c.lower() for i, c in enumerate(t))
def transform_vaporwave(t): return " ".join(t.replace(" ", ""))
def transform_morse(t):
    return " ".join(MORSE.get(c, "/") for c in t.lower())
def transform_binary_text(t):
    return " ".join(format(ord(c), "08b") for c in t)
def transform_repeat3(t): return (t + " ") * 3
def transform_wordwrap(t): return textwrap.fill(t, width=40)
def transform_remove_vowels(t): return re.sub(r"[aeiouAEIOU]", "", t)
def transform_remove_spaces(t): return t.replace(" ", "")
def transform_shuffle_letters(t):
    chars = list(t); random.shuffle(chars); return "".join(chars)

def analysis_word_count(t): return f"**{len(t.split())}** words"
def analysis_char_count(t): return f"**{len(t)}** characters"
def analysis_sentence_count(t):
    return f"**{len(re.findall(r'[.!?]+', t)) or 1}** sentence(s)"
def analysis_reading_time(t):
    return f"About **{max(1, round(len(t.split()) / 200 * 60))} seconds** to read"
def analysis_longest_word(t):
    words = re.findall(r"\w+", t)
    return f"Longest: **{max(words, key=len) if words else '-'}**"
def analysis_unique_words(t):
    return f"**{len(set(w.lower() for w in re.findall(r'\\w+', t)))}** unique words"
def analysis_vowels(t): return f"**{sum(c in 'aeiouAEIOU' for c in t)}** vowels"
def analysis_consonants(t):
    return f"**{sum(c.isalpha() and c not in 'aeiouAEIOU' for c in t)}** consonants"
def analysis_digits(t): return f"**{sum(c.isdigit() for c in t)}** digits"
def analysis_spaces(t): return f"**{t.count(' ')}** spaces"
def analysis_lines(t): return f"**{len(t.splitlines()) or 1}** lines"
def analysis_avg_word_length(t):
    words = re.findall(r"\w+", t)
    return f"Average word length: **{sum(map(len, words)) / max(1, len(words)):.1f}**"
def analysis_uppercase_count(t): return f"**{sum(c.isupper() for c in t)}** uppercase"
def analysis_lowercase_count(t): return f"**{sum(c.islower() for c in t)}** lowercase"
def analysis_palindrome(t):
    s = re.sub(r"[^a-z0-9]", "", t.lower())
    return "**Yes**, palindrome ✅" if s and s == s[::-1] else "**No**, not a palindrome"
def analysis_frequency_top(t):
    from collections import Counter
    top = Counter(w.lower() for w in re.findall(r"\w+", t)).most_common(5)
    return ", ".join(f"{w}×{c}" for w, c in top) or "No words"
def analysis_starts_with_vowel(t):
    return "**Yes**" if t.strip()[:1].lower() in "aeiou" else "**No**"
def analysis_syllables(t):
    return f"About **{sum(max(1, len(re.findall(r'[aeiouy]+', w.lower()))) for w in re.findall(r'\\w+', t))}** syllables"

def encode_base64(t): return base64.b64encode(t.encode()).decode()
def encode_base64_decode(t): return base64.b64decode(t).decode()
def encode_hex_encode(t): return t.encode().hex()
def encode_hex_decode(t): return bytes.fromhex(t).decode()
def encode_url_encode(t): return urllib.parse.quote(t)
def encode_url_decode(t): return urllib.parse.unquote(t)
def encode_binary_encode(t): return " ".join(format(ord(c), "08b") for c in t)
def encode_octal_encode(t): return " ".join(format(ord(c), "o") for c in t)
def encode_roman(t):
    n = int(t); vals = [(1000,"M"),(900,"CM"),(500,"D"),(400,"CD"),(100,"C"),
        (90,"XC"),(50,"L"),(40,"XL"),(10,"X"),(9,"IX"),(5,"V"),(4,"IV"),(1,"I")]
    out = ""
    for v, s in vals:
        while n >= v:
            out += s; n -= v
    return out
def encode_unroman(t):
    vals = {"I":1,"V":5,"X":10,"L":50,"C":100,"D":500,"M":1000}; total = 0; prev = 0
    for c in reversed(t.upper()):
        v = vals[c]; total += -v if v < prev else v; prev = max(prev, v)
    return str(total)
def encode_md5(t): return hashlib.md5(t.encode()).hexdigest()
def encode_sha1(t): return hashlib.sha1(t.encode()).hexdigest()
def encode_sha256(t): return hashlib.sha256(t.encode()).hexdigest()
def encode_sha512(t): return hashlib.sha512(t.encode()).hexdigest()
def encode_crc32(t): return str(binascii.crc32(t.encode()) & 0xffffffff)
def encode_json_format(t): return json.dumps(json.loads(t), indent=2)
def encode_json_validate(t):
    json.loads(t); return "Valid JSON ✅"
def encode_reverse_words(t): return " ".join(t.split()[::-1])
def encode_atbash(t):
    return t.translate(str.maketrans(
        "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ",
        "zyxwvutsrqponmlkjihgfedcbaZYXWVUTSRQPONMLKJIHGFEDCBA"))
def encode_caesar3(t):
    return "".join(chr((ord(c) - 97 + 3) % 26 + 97) if c.islower()
                   else chr((ord(c) - 65 + 3) % 26 + 65) if c.isupper() else c
                   for c in t)

ANIMALS = "fox wolf panda tiger lion eagle shark whale owl bear cat dog horse rabbit penguin koala zebra giraffe elephant monkey".split()
COUNTRIES = "Japan Brazil Canada Egypt France Germany India Italy Kenya Mexico Norway Peru Spain Sweden Thailand Turkey Vietnam Argentina Chile Denmark Finland Greece Hungary Iceland Ireland Jamaica".split()
JOKES = ["Why did the developer go broke? He used up all his cache.",
 "Why do programmers prefer dark mode? Light attracts bugs.",
 "There are only 10 types of people: those who understand binary and those who don't.",
 "Why did the scarecrow win an award? He was outstanding in his field."]
RIDDLES = ["What has keys but can't open a lock? A piano.",
 "What gets wetter the more it dries? A towel.",
 "What has a head and a tail but no body? A coin."]
WORDS = "nebula quantum velvet harbor crystal ember orbit willow cipher meadow rocket lunar solar comet drift echo flare glacier horizon ivory jungle".split()
def random_coin(): return random.choice(["Heads 🪙", "Tails 🪙"])
def random_dice(): return f"🎲 **{random.randint(1, 6)}**"
def random_d20(): return f"🎲 **{random.randint(1, 20)}**"
def random_d100(): return f"🎲 **{random.randint(1, 100)}**"
def random_card():
    return f"**{random.choice('A23456789JQK')}{random.choice(['10']) if random.random()<0 else ''} of {random.choice(['♠ Spades','♥ Hearts','♦ Diamonds','♣ Clubs'])}**"
def random_number(): return f"**{random.randint(1, 1000):,}**"
def random_password():
    chars = string.ascii_letters + string.digits + "!@#$%"
    return "`" + "".join(random.choice(chars) for _ in range(16)) + "`"
def random_pin(): return f"`{random.randint(0, 9999):04d}`"
def random_uuid(): return f"`{uuid.uuid4()}`"
def random_hex_color(): return f"`#{random.randint(0, 0xffffff):06X}`"
def random_emoji(): return random.choice("🔥 ⭐ 🎉 🐱 🚀 💎 🌙 ⚡ 🎮 🏆".split())
def random_animal(): return f"**{random.choice(ANIMALS).title()}**"
def random_country(): return f"**{random.choice(COUNTRIES)}**"
def random_joke(): return random.choice(JOKES)
def random_riddle(): return random.choice(RIDDLES)
def random_eightball():
    return random.choice(["Yes, definitely 🎱", "Ask again later 🎱",
                          "Outlook good 🎱", "Very doubtful 🎱", "Signs point to yes 🎱"])
def random_slot():
    reels = [random.choice("🍒🍋⭐💎🔔") for _ in range(3)]
    return " ".join(reels) + (" — **JACKPOT!** 🎰" if len(set(reels)) == 1 else "")
def random_roulette(): return f"**{random.randint(0, 36)}** {random.choice(['🔴','⚫','🟢'])}"
def random_lottery():
    return "**" + " ".join(str(n) for n in sorted(random.sample(range(1, 50), 6))) + "**"
def random_name():
    return f"**{random.choice(['Nova','Kai','Zara','Leo','Mira','Finn','Ivy','Omar'])} {random.choice(['Storm','Vale','Ryder','Moon','Fox','Stone'])}**"
def random_username():
    return f"`{random.choice(WORDS)}_{random.choice(WORDS)}{random.randint(10, 99)}`"
def random_word(): return f"**{random.choice(WORDS)}**"
def _items(t): return [x.strip() for x in re.split(r"[,\n]", t) if x.strip()]
def random_team_split(t):
    items = _items(t); random.shuffle(items)
    half = (len(items) + 1) // 2
    return f"Team A: {', '.join(items[:half])}\nTeam B: {', '.join(items[half:])}" if items else "Give names separated by commas."
def random_pick(t):
    items = _items(t)
    return f"Picked: **{random.choice(items)}**" if items else "Give options separated by commas."
def random_shuffle(t):
    items = _items(t); random.shuffle(items)
    return ", ".join(items) or "Give items separated by commas."

COUNTRY_CODES = {"japan":"JP 🇯🇵","india":"IN 🇮🇳","pakistan":"PK 🇵🇰","bangladesh":"BD 🇧🇩",
 "usa":"US 🇺🇸","uk":"GB 🇬🇧","germany":"DE 🇩🇪","france":"FR 🇫🇷","brazil":"BR 🇧🇷",
 "canada":"CA 🇨🇦","australia":"AU 🇦🇺","italy":"IT 🇮🇹","spain":"ES 🇪🇸","turkey":"TR 🇹🇷",
 "indonesia":"ID 🇮🇩","malaysia":"MY 🇲🇾","singapore":"SG 🇸🇬","uae":"AE 🇦🇪","saudi":"SA 🇸🇦"}
CURRENCIES = {"usd":"$ dollar","eur":"€ euro","gbp":"£ pound","inr":"₹ rupee",
 "pkr":"Rs rupee","bdt":"৳ taka","jpy":"¥ yen","aud":"A$ dollar","cad":"C$ dollar"}
HTTP = {"200":"OK","201":"Created","204":"No Content","301":"Moved Permanently",
 "302":"Found","400":"Bad Request","401":"Unauthorized","403":"Forbidden",
 "404":"Not Found","429":"Too Many Requests","500":"Internal Server Error",
 "502":"Bad Gateway","503":"Service Unavailable"}
PORTS = {"80":"HTTP","443":"HTTPS","22":"SSH","21":"FTP","25":"SMTP","53":"DNS",
 "3306":"MySQL","5432":"PostgreSQL","6379":"Redis","27017":"MongoDB","25565":"Minecraft"}
ELEMENTS = {"h":"Hydrogen (1)","he":"Helium (2)","c":"Carbon (6)","n":"Nitrogen (7)",
 "o":"Oxygen (8)","na":"Sodium (11)","mg":"Magnesium (12)","al":"Aluminium (13)",
 "si":"Silicon (14)","s":"Sulfur (16)","cl":"Chlorine (17)","k":"Potassium (19)",
 "ca":"Calcium (20)","fe":"Iron (26)","cu":"Copper (29)","zn":"Zinc (30)",
 "ag":"Silver (47)","au":"Gold (79)","pb":"Lead (82)","u":"Uranium (92)"}
def info_ascii(t):
    return " ".join(f"{c}={ord(c)}" for c in t[:30]) or "Give text."
def info_unicode(t):
    return " ".join(f"U+{ord(c):04X}" for c in t[:30]) or "Give text."
def info_char_info(t):
    c = t[:1]
    return f"`{c}` — code {ord(c)}, {'letter' if c.isalpha() else 'digit' if c.isdigit() else 'symbol'}" if c else "Give a character."
def info_country_code(t):
    return COUNTRY_CODES.get(t.strip().lower(), "Unknown — try japan, india, usa, uk…")
def info_currency_symbol(t):
    return CURRENCIES.get(t.strip().lower(), "Unknown — try usd, eur, inr, bdt…")
def info_http_status(t): return HTTP.get(t.strip(), "Unknown status code.")
def info_port_lookup(t): return PORTS.get(t.strip(), "Unknown port.")
def info_element(t): return ELEMENTS.get(t.strip().lower(), "Unknown — try fe, au, o, h…")
def info_phone_code(t):
    codes = {"india":"+91","pakistan":"+92","bangladesh":"+880","usa":"+1","uk":"+44",
             "uae":"+971","saudi":"+966","indonesia":"+62","malaysia":"+60"}
    return codes.get(t.strip().lower(), "Unknown country.")
def info_extension(t):
    ext = {"png":"image","jpg":"image","mp4":"video","mp3":"audio","pdf":"document",
           "zip":"archive","py":"Python code","js":"JavaScript","exe":"Windows program"}
    return ext.get(t.strip().lower().lstrip("."), "Unknown extension.")
def info_leap_year(t):
    y = int(t) if t.strip().isdigit() else datetime.date.today().year
    return f"**{y}** {'is' if calendar.isleap(y) else 'is not'} a leap year."
def info_day_of_week(t):
    try:
        d = datetime.date.fromisoformat(t.strip())
    except Exception:
        d = datetime.date.today()
    return f"{d.isoformat()} is a **{d.strftime('%A')}**."
def info_age(t):
    try:
        born = datetime.date.fromisoformat(t.strip())
    except Exception:
        return "Give your birth date like `2005-06-15`."
    today = datetime.date.today()
    age = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
    return f"Age: **{age} years** ({(today - born).days:,} days old)"
def info_date_diff(t):
    parts = t.split()
    try:
        a, b = (datetime.date.fromisoformat(p) for p in parts[:2])
    except Exception:
        return "Give two dates like `2026-01-01 2026-12-31`."
    return f"**{abs((b - a).days):,} days** apart."
def info_timestamp_convert(t):
    try:
        ts = int(float(t))
    except Exception:
        return "Give a unix timestamp."
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime(
        "%Y-%m-%d %H:%M:%S UTC")
def info_moon_phase(t):
    days = (datetime.date.today() - datetime.date(2000, 1, 6)).days % 29.53
    phase = ["🌑 New", "🌒 Waxing crescent", "🌓 First quarter", "🌔 Waxing gibbous",
             "🌕 Full", "🌖 Waning gibbous", "🌗 Last quarter", "🌘 Waning crescent"]
    return phase[int(days / 29.53 * 8) % 8] + " moon tonight (approx)."
def info_zodiac(t):
    try:
        m, d = (int(x) for x in t.strip().split("-")[-2:])
    except Exception:
        return "Give month-day like `06-15`."
    signs = [(1,19,"♑ Capricorn"),(2,18,"♒ Aquarius"),(3,20,"♓ Pisces"),
             (4,19,"♈ Aries"),(5,20,"♉ Taurus"),(6,20,"♊ Gemini"),
             (7,22,"♋ Cancer"),(8,22,"♌ Leo"),(9,22,"♍ Virgo"),
             (10,22,"♎ Libra"),(11,21,"♏ Scorpio"),(12,21,"♐ Sagittarius"),
             (12,31,"♑ Capricorn")]
    for sm, sd, name in signs:
        if (m, d) <= (sm, sd):
            return name
    return "♑ Capricorn"
def info_birthstone(t):
    stones = "Garnet Amethyst Aquamarine Diamond Emerald Pearl Ruby Peridot Sapphire Opal Topaz Turquoise".split()
    try:
        return f"**{stones[int(t) - 1]}**"
    except Exception:
        return "Give a month number 1-12."
def info_planet_fact(t):
    facts = {"mercury":"Smallest planet, year = 88 days.","venus":"Hottest planet, spins backwards.",
             "earth":"Only known planet with life.","mars":"Home of Olympus Mons, tallest volcano.",
             "jupiter":"Largest planet; Great Red Spot storm.","saturn":"Rings are mostly ice.",
             "uranus":"Rotates on its side.","neptune":"Fastest winds in the solar system."}
    return facts.get(t.strip().lower(), "Try mercury…neptune.")
def info_unit_symbol(t):
    units = {"metre":"m","kilogram":"kg","second":"s","ampere":"A","kelvin":"K",
             "mole":"mol","candela":"cd","newton":"N","joule":"J","watt":"W"}
    return units.get(t.strip().lower(), "Unknown SI unit.")

def time_now_utc(t):
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
def time_unix_now(t): return f"`{int(time.time())}`"
def time_add_days(t):
    try:
        days = int(t)
    except Exception:
        return "Give a number of days."
    return f"In {days} days: **{(datetime.date.today() + datetime.timedelta(days=days)).isoformat()}**"
def time_days_between(t): return info_date_diff(t)
def time_weeks_between(t):
    parts = t.split()
    try:
        a, b = (datetime.date.fromisoformat(p) for p in parts[:2])
    except Exception:
        return "Give two dates."
    return f"**{abs((b - a).days) / 7:.1f} weeks** apart."
def time_hours_between(t):
    return time_days_between(t) + " (×24 for hours)"
def time_minutes_to_hours(t):
    try:
        return f"**{float(t) / 60:.2f} hours**"
    except Exception:
        return "Give minutes."
def time_seconds_to_minutes(t):
    try:
        return f"**{float(t) / 60:.2f} minutes**"
    except Exception:
        return "Give seconds."
def time_age_in_days(t): return info_age(t)
def time_next_leap(t):
    y = datetime.date.today().year
    while not calendar.isleap(y):
        y += 1
    return f"Next leap year: **{y}**"
def time_year_progress(t):
    today = datetime.date.today()
    start = datetime.date(today.year, 1, 1)
    return f"**{(today - start).days / 365 * 100:.1f}%** of {today.year} passed."
def time_month_days(t):
    try:
        y, m = (int(x) for x in t.strip().split("-")[:2])
    except Exception:
        today = datetime.date.today(); y, m = today.year, today.month
    return f"**{calendar.monthrange(y, m)[1]} days** in {y}-{m:02d}."
def time_quarter(t):
    today = datetime.date.today()
    return f"We are in **Q{(today.month - 1) // 3 + 1} {today.year}**."
def time_week_number(t):
    return f"Week **{datetime.date.today().isocalendar()[1]}** of the year."
def time_epoch_to_date(t): return info_timestamp_convert(t)

def _rgb(t):
    t = t.strip().lstrip("#")
    if len(t) != 6:
        raise ValueError
    return tuple(int(t[i:i+2], 16) for i in (0, 2, 4))
def _hex(rgb): return "#%02X%02X%02X" % tuple(max(0, min(255, int(c))) for c in rgb)
def color_hex_to_rgb(t):
    r, g, b = _rgb(t); return f"rgb({r}, {g}, {b})"
def color_rgb_to_hex(t):
    parts = [int(x) for x in re.split(r"[,\s]+", t.strip()) if x]
    return f"`{_hex(parts[:3])}`"
def color_invert(t):
    r, g, b = _rgb(t); return f"`{_hex((255-r, 255-g, 255-b))}`"
def color_lighten(t):
    r, g, b = _rgb(t)
    return f"`{_hex(tuple(c + (255-c)*0.3 for c in (r,g,b)))}`"
def color_darken(t):
    r, g, b = _rgb(t); return f"`{_hex(tuple(c*0.7 for c in (r,g,b)))}`"
def color_complementary(t):
    r, g, b = [c/255 for c in _rgb(t)]
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    r2, g2, b2 = colorsys.hls_to_rgb((h + 0.5) % 1, l, s)
    return f"`{_hex((r2*255, g2*255, b2*255))}`"
def color_random_color(t): return f"`#{random.randint(0, 0xffffff):06X}`"
def color_luminance(t):
    r, g, b = [c/255 for c in _rgb(t)]
    return f"Luminance: **{0.2126*r + 0.7152*g + 0.0722*b:.3f}**"
def color_contrast_note(t):
    r, g, b = [c/255 for c in _rgb(t)]
    lum = 0.2126*r + 0.7152*g + 0.0722*b
    return "Use **white text** on this color." if lum < 0.5 else "Use **black text** on this color."
def color_mix_red(t):
    r, g, b = _rgb(t); return f"`{_hex(((r+255)/2, g/2, b/2))}`"
def color_grayscale(t):
    r, g, b = _rgb(t); v = int(0.299*r + 0.587*g + 0.114*b)
    return f"`{_hex((v, v, v))}`"
def color_sepia_note(t):
    r, g, b = _rgb(t)
    return f"`{_hex((min(255, r*0.9+40), g*0.75+25, b*0.55))}`"
def color_hue_rotate(t):
    r, g, b = [c/255 for c in _rgb(t)]
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    r2, g2, b2 = colorsys.hls_to_rgb((h + 1/3) % 1, l, s)
    return f"`{_hex((r2*255, g2*255, b2*255))}`"
def color_css_name(t):
    names = {"#FF0000":"red","#00FF00":"lime","#0000FF":"blue","#FFFFFF":"white",
             "#000000":"black","#FFFF00":"yellow","#FF00FF":"magenta","#00FFFF":"cyan"}
    return names.get("#" + t.strip().lstrip("#").upper(), "No exact CSS name — custom shade.")
def color_palette(t):
    base = _rgb(t)
    shades = [_hex(tuple(c*f for c in base)) for f in (0.4, 0.7, 1.0)]
    shades += [_hex(tuple(c + (255-c)*f for c in base)) for f in (0.35, 0.65)]
    return " ".join(f"`{s}`" for s in shades)
