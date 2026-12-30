import time
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import asyncio
import json
import base64
import binascii
import re
import secrets

# Автозагрузка .env для DEADPOOL — до импорта ai и auth.
_ENV_FILE = Path(__file__).resolve().parent / ".env"
if _ENV_FILE.is_file():
    for _line in _ENV_FILE.read_text(encoding="utf-8").splitlines():
        _line = _line.strip()
        if not _line or _line.startswith("#") or "=" not in _line:
            continue
        _key, _value = _line.split("=", 1)
        _key = _key.strip()
        if _key.startswith("export "):
            _key = _key[7:].strip()
        _value = _value.strip()
        if len(_value) >= 2 and _value[0] == _value[-1] and _value[0] in ("'", '"'):
            _value = _value[1:-1]
        elif " #" in _value:
            _value = _value.split(" #", 1)[0].rstrip()
        if _key:
            os.environ.setdefault(_key, _value)



from ai import generate_reply
from auth import init_db, init_chat_tables, save_user_chats, get_user_chats, delete_user_chat, register_user, authenticate_user, create_session, get_session_user, revoke_session, init_subscription_tables, get_subscription, get_owner_stats, PLAN_CATALOG
from feedback import init_feedback_tables, set_site_rating, get_user_feedback, save_site_suggestion, get_owner_feedback
from analytics import init_analytics_tables, classify_analytics_category, record_analytics_event, get_owner_analytics

BASE_DIR = Path(__file__).resolve().parent
HTML_FILE = BASE_DIR / "app" / "templates" / "index.html"



def prepare_speech_text(text):
    """Преобразует цифровые значения в русскую разговорную речь."""
    import re
    # Раскрываем МКС с учётом падежа после предлогов.
    def mks_preposition_repl(m):
        prep = m.group(1)
        if prep.lower() == "на":
            phrase = "Международной космической станции"
        else:
            phrase = "Международной космической станции"

        if prep[0].isupper():
            prep = prep.capitalize()
        return prep + " " + phrase

    text = re.sub(
        r"\b(на|к)\s+МКС\b",
        mks_preposition_repl,
        text,
        flags=re.IGNORECASE
    )
    text = re.sub(
        r"\bМКС\b",
        "Международная космическая станция",
        text,
        flags=re.IGNORECASE
    )

    ones_m = ["", "один", "два", "три", "четыре", "пять",
              "шесть", "семь", "восемь", "девять"]
    ones_f = ["", "одна", "две", "три", "четыре", "пять",
              "шесть", "семь", "восемь", "девять"]
    teens = ["десять", "одиннадцать", "двенадцать", "тринадцать",
             "четырнадцать", "пятнадцать", "шестнадцать",
             "семнадцать", "восемнадцать", "девятнадцать"]
    tens = ["", "", "двадцать", "тридцать", "сорок", "пятьдесят",
            "шестьдесят", "семьдесят", "восемьдесят", "девяносто"]
    hundreds = ["", "сто", "двести", "триста", "четыреста",
                "пятьсот", "шестьсот", "семьсот",
                "восемьсот", "девятьсот"]

    def under_1000(n, feminine=False):
        words = []
        h, rest = divmod(n, 100)
        t, u = divmod(rest, 10)
        if h:
            words.append(hundreds[h])
        if t == 1:
            words.append(teens[u])
        else:
            if t:
                words.append(tens[t])
            if u:
                words.append((ones_f if feminine else ones_m)[u])
        return " ".join(words)

    def plural_form(n, forms):
        n %= 100
        if 11 <= n <= 14:
            return forms[2]
        n %= 10
        if n == 1:
            return forms[0]
        if 2 <= n <= 4:
            return forms[1]
        return forms[2]

    def cardinal(n):
        if n == 0:
            return "ноль"
        if n < 0:
            return "минус " + cardinal(-n)
        if n >= 10**12:
            return " ".join(str(n))
        parts = []
        billions, n = divmod(n, 1_000_000_000)
        millions, n = divmod(n, 1_000_000)
        thousands, rest = divmod(n, 1000)

        if billions:
            parts.append(under_1000(billions) + " " +
                         plural_form(billions, ("миллиард", "миллиарда", "миллиардов")))
        if millions:
            parts.append(under_1000(millions) + " " +
                         plural_form(millions, ("миллион", "миллиона", "миллионов")))
        if thousands:
            parts.append(under_1000(thousands, True) + " " +
                         plural_form(thousands, ("тысяча", "тысячи", "тысяч")))
        if rest:
            parts.append(under_1000(rest))
        return " ".join(parts)

    def genitive(n):
        """Форма после 'от ... до ...'."""
        if n < 0:
            return "минус " + genitive(-n)

        special = {
            0: "нуля",
            1: "одного", 2: "двух", 3: "трёх", 4: "четырёх",
            5: "пяти", 6: "шести", 7: "семи", 8: "восьми",
            9: "девяти", 10: "десяти",
            11: "одиннадцати", 12: "двенадцати",
            13: "тринадцати", 14: "четырнадцати",
            15: "пятнадцати", 16: "шестнадцати",
            17: "семнадцати", 18: "восемнадцати",
            19: "девятнадцати",
            20: "двадцати", 30: "тридцати",
            40: "сорока", 50: "пятидесяти",
            60: "шестидесяти", 70: "семидесяти",
            80: "восьмидесяти", 90: "девяноста",
        }

        if n in special:
            return special[n]

        hundreds = {
            1: "ста", 2: "двухсот", 3: "трёхсот",
            4: "четырёхсот", 5: "пятисот",
            6: "шестисот", 7: "семисот",
            8: "восьмисот", 9: "девятисот",
        }

        if 100 <= n < 1000:
            h, rest = divmod(n, 100)
            return hundreds[h] + (" " + genitive(rest) if rest else "")

        if n >= 1000:
            thousands, rest = divmod(n, 1000)

            if thousands == 1:
                prefix = "одной тысячи"
            elif thousands < 1000:
                prefix = genitive(thousands) + " тысяч"
            else:
                prefix = cardinal(thousands) + " тысяч"

            return prefix + (" " + genitive(rest) if rest else "")

        if 20 < n < 100:
            tens, ones = divmod(n, 10)
            tens_word = {
                2: "двадцати", 3: "тридцати",
                4: "сорока", 5: "пятидесяти",
                6: "шестидесяти", 7: "семидесяти",
                8: "восьмидесяти", 9: "девяноста",
            }[tens]
            return tens_word + (" " + genitive(ones) if ones else "")

        return cardinal(n)

    def number_value(raw):
        raw = raw.replace("\u00a0", " ").strip()
        if raw.lower().startswith("минус "):
            return -int(raw.split()[-1])
        return int(raw.replace(" ", ""))

    result = str(text)

    # Даты ДД.ММ.ГГГГ — до обработки версий и десятичных дробей.
    months = {
        1: "января", 2: "февраля", 3: "марта",
        4: "апреля", 5: "мая", 6: "июня",
        7: "июля", 8: "августа", 9: "сентября",
        10: "октября", 11: "ноября", 12: "декабря"
    }
    day_words = {
        1: "первое", 2: "второе", 3: "третье",
        4: "четвёртое", 5: "пятое", 6: "шестое",
        7: "седьмое", 8: "восьмое", 9: "девятое",
        10: "десятое", 11: "одиннадцатое",
        12: "двенадцатое", 13: "тринадцатое",
        14: "четырнадцатое", 15: "пятнадцатое",
        16: "шестнадцатое", 17: "семнадцатое",
        18: "восемнадцатое", 19: "девятнадцатое",
        20: "двадцатое", 21: "двадцать первое",
        22: "двадцать второе", 23: "двадцать третье",
        24: "двадцать четвёртое", 25: "двадцать пятое",
        26: "двадцать шестое", 27: "двадцать седьмое",
        28: "двадцать восьмое", 29: "двадцать девятое",
        30: "тридцатое", 31: "тридцать первое"
    }

    def date_repl(m):
        day, month, year = map(int, m.groups())
        if day not in day_words or month not in months:
            return m.group(0)
        return f"{day_words[day]} {months[month]} {cardinal(year)}"

    result = re.sub(
        r"(?<!\d)(\d{2})\.(\d{2})\.(\d{4})(?!\d)",
        date_repl, result
    )

    # Время ЧЧ:ММ.
    def time_repl(m):
        hour, minute = map(int, m.groups())
        if hour > 23 or minute > 59:
            return m.group(0)
        h100 = hour % 100
        if 11 <= h100 <= 14:
            hour_word = "часов"
        elif hour % 10 == 1:
            hour_word = "час"
        elif hour % 10 in (2, 3, 4):
            hour_word = "часа"
        else:
            hour_word = "часов"

        m100 = minute % 100
        if 11 <= m100 <= 14:
            minute_word = "минут"
        elif minute % 10 == 1:
            minute_word = "минута"
        elif minute % 10 in (2, 3, 4):
            minute_word = "минуты"
        else:
            minute_word = "минут"

        minute_words = cardinal(minute)
        if minute % 10 == 1 and minute % 100 != 11:
            minute_words = "одна" if minute == 1 else minute_words.replace(" один", " одна")

        return f"{cardinal(hour)} {hour_word} {minute_words} {minute_word}"

    result = re.sub(
        r"(?<!\d)(\d{1,2}):(\d{2})(?!\d)",
        time_repl, result
    )

    # Минус перед числом.
    result = re.sub(r"(?<![\w\d])[−–-](?=\d)", "минус ", result)

    # Половинные значения процентов.
    def percent_half_repl(m):
        whole = int(m.group(1))
        if whole == 0:
            return "половина процента"
        if whole == 1:
            return "полтора процента"
        return f"{cardinal(whole)} с половиной процента"

    result = re.sub(
        r"(?<!\w)(\d+)[,.]5\s*%",
        percent_half_repl,
        result
    )

    # Остальные проценты.
    result = re.sub(r"(?<=\d)\s*%", " процентов", result)

    # Числа с единицами измерения: сохраняем число и правильно склоняем единицу.
    def unit_form(raw, forms):
        n = int(raw) % 100
        if 11 <= n <= 14:
            return forms[2]
        n %= 10
        if n == 1:
            return forms[0]
        if 2 <= n <= 4:
            return forms[1]
        return forms[2]

    def unit_repl(m):
        raw = m.group(1)
        fraction = m.group(2)
        unit = m.group(3).lower()
        raw_number = number_value(raw)

        if fraction is not None:
            whole = int(raw)
            whole_words = cardinal(whole)
            if whole == 1:
                whole_words = "одна"
            elif whole == 2:
                whole_words = "две"

            denom = {
                1: "десятых",
                2: "сотых",
                3: "тысячных",
                4: "десятитысячных",
                5: "стотысячных",
                6: "миллионных",
            }.get(len(fraction), "долей")

            unit_word = {
                "кг": "килограмма",
                "гб": "гигабайта",
                "км": "километра",
                "м": "метра",
                "м/с": "метра в секунду",
                "км/ч": "километра в час",
                "км/с": "километра в секунду",
            }[unit]

            if fraction == "5" and unit in ("км", "м", "м/с", "км/ч", "км/с"):
                if whole == 0:
                    return f"половина {unit_word}"
                if whole == 1:
                    return f"полтора {unit_word}"
                return f"{cardinal(whole)} с половиной {unit_word}"
            whole_form = "целая" if whole == 1 else "целых"

            return (
                f"{whole_words} {whole_form} "
                f"{cardinal(int(fraction))} {denom} {unit_word}"
            )

        forms = {
            "кг": ("килограмм", "килограмма", "килограммов"),
            "гб": ("гигабайт", "гигабайта", "гигабайтов"),
            "км": ("километр", "километра", "километров"),
            "м": ("метр", "метра", "метров"),
            "м/с": ("метр в секунду", "метра в секунду", "метров в секунду"),
            "км/ч": ("километр в час", "километра в час", "километров в час"),
            "км/с": ("километр в секунду", "километра в секунду", "километров в секунду"),
        }[unit]
        return f"{cardinal(raw_number)} {unit_form(str(raw_number), forms)}"

    result = re.sub(
        r"(?i)(?<!\w)(\d+(?:[ \u00a0]\d{3})*)(?:[,.](\d+))?\s*(кг|гб|км/ч|км/с|м/с|км|м)\b",
        unit_repl,
        result,
    )

    # Версии программ и устройств: 3.14.10 -> три четырнадцать десять.
    def version_repl(m):
        return " ".join(cardinal(int(part)) for part in m.group(1).split("."))

    result = re.sub(
        r"(?<!\w)(\d+(?:\.\d+){2,})(?!\w)",
        version_repl,
        result
    )

    # ИИ произносится как «искусственный интеллект».
    result = re.sub(
        r"(?<![А-ЯЁа-яё])ИИ(?![А-ЯЁа-яё])",
        "искусственный интеллект",
        result,
        flags=re.IGNORECASE
    )

    # Нормализация русских аббревиатур для голосового синтеза.
    acronym_words = {
        "МКС": "Международная космическая станция",
        "РФ": "Российская Федерация",
        "США": "Соединённые Штаты Америки",
        "ООН": "Организация Объединённых Наций",
        "СССР": "Советский Союз",
        "РАН": "Российская академия наук",
        "МГУ": "Московский государственный университет",
        "МЧС": "Министерство по чрезвычайным ситуациям",
        "МВД": "Министерство внутренних дел",
        "ФСБ": "Федеральная служба безопасности",
    }

    # Эти сокращения естественно произносятся как слова.
    acronym_readable = {
        "НАТО": "нато",
        "ЮНЕСКО": "юнеско",
        "МИД": "мид",
        "ТАСС": "тасс",
        "ВУЗ": "вуз",
        "ЗАГС": "загс",
    }

    letter_names = {
        "А": "а", "Б": "бэ", "В": "вэ", "Г": "гэ",
        "Д": "дэ", "Е": "е", "Ё": "ё", "Ж": "жэ",
        "З": "зэ", "И": "и", "Й": "и краткое",
        "К": "ка", "Л": "эль", "М": "эм", "Н": "эн",
        "О": "о", "П": "пэ", "Р": "эр", "С": "эс",
        "Т": "тэ", "У": "у", "Ф": "эф", "Х": "ха",
        "Ц": "цэ", "Ч": "че", "Ш": "ша", "Щ": "ща",
        "Ъ": "твёрдый знак", "Ы": "ы",
        "Ь": "мягкий знак", "Э": "э", "Ю": "ю", "Я": "я",
    }

    def normalize_acronym(match):
        word = match.group(0)
        upper = word.upper()

        if upper in acronym_words:
            return acronym_words[upper]

        if upper in acronym_readable:
            return acronym_readable[upper]

        return "-".join(letter_names.get(ch, ch.lower()) for ch in upper)

    result = re.sub(
        r"(?<![А-ЯЁ])[А-ЯЁ]{2,8}(?![А-ЯЁ])",
        normalize_acronym,
        result
    )

    # Англоязычные технические сокращения.
    english_acronyms = {
        "FPS": "эф-пэ-эс",
        "GPU": "джи-пи-ю",
        "CPU": "си-пи-ю",
        "SSD": "эс-эс-ди",
        "API": "эй-пи-ай",
        "HTTP": "эйч-ти-ти-пи",
        "URL": "ю-ар-эль",
    }

    result = re.sub(
        r"(?<![A-Za-z])[A-Za-z]{2,8}(?![A-Za-z])",
        lambda m: english_acronyms.get(m.group(0).upper(), m.group(0)),
        result,
        flags=re.IGNORECASE
    )

    # Склоняем млн и млрд по числу перед сокращением.
    def scale_abbr_repl(m):
        raw = m.group(1).strip()
        n = int(re.sub(r"[ \u00a0]", "", raw))
        abbr = m.group(2).lower()

        if abbr == "млрд":
            forms = ("миллиард", "миллиарда", "миллиардов")
        else:
            forms = ("миллион", "миллиона", "миллионов")

        return raw + " " + plural_form(n, forms)

    result = re.sub(
        r"(?<!\w)(\d[\d \u00a0]*)\s*(млн|млрд)\b",
        scale_abbr_repl,
        result,
        flags=re.IGNORECASE
    )

    # Сокращения и обозначения единиц.
    replacements = [
        (r"\bкм\s*/\s*с\b", "километров в секунду"),
        (r"\bкм\s*/\s*ч\b", "километров в час"),
        (r"\bкм\b", "километров"),
        (r"\bмлн\b", "миллионов"),
        (r"\bмлрд\b", "миллиардов"),
        (r"\bтыс\.", "тысяч"),
        (r"\bа\.е\.", "астрономических единиц"),
    ]
    for pattern, replacement in replacements:
        result = re.sub(pattern, replacement, result, flags=re.IGNORECASE)

    # Обозначение градусов Цельсия.
    result = re.sub(r"\s*°\s*C\b", " градусов Цельсия", result, flags=re.IGNORECASE)

    # Диапазоны с миллионами, миллиардами и тысячами.
    scale_words = {
        "миллионов": "миллионов",
        "миллиарда": "миллиардов",
        "миллиардов": "миллиардов",
        "тысяч": "тысяч",
    }

    def range_repl(m):
        a, b, scale = m.group(1), m.group(2), m.group(3)
        return f"от {genitive(number_value(a))} до {genitive(number_value(b))} {scale_words.get(scale.lower(), scale)}"

    result = re.sub(
        r"(?<!\w)(\d{1,3}(?:[ \u00a0]\d{3})*|\d+)\s*[–—-]\s*"
        r"(\d{1,3}(?:[ \u00a0]\d{3})*|\d+)\s+(миллионов|миллиарда|миллиардов|тысяч)\b",
        range_repl, result, flags=re.IGNORECASE
    )

    # Десятичные диапазоны с правильным родительным падежом.
    def decimal_range_value(raw):
        whole_text, fraction = re.split(r"[,.]", raw)
        whole = int(whole_text)
        fraction_value = int(fraction)
        denominator = 10 ** len(fraction)

        def feminine_genitive(n):
            words = genitive(n)
            if n % 10 == 1 and n % 100 != 11:
                if words.endswith("одного"):
                    words = words[:-6] + "одной"
                elif n == 1:
                    words = "одной"
                elif words.endswith(" одного"):
                    words = words[:-7] + " одной"
            return words

        if fraction_value * 2 == denominator:
            if whole == 0:
                return "половины"
            if whole == 1:
                return "полутора"
            return f"{genitive(whole)} с половиной"

        if fraction_value * 4 == denominator:
            fraction_words = "одной четверти"
        elif fraction_value * 4 == 3 * denominator:
            fraction_words = "трёх четвертей"
        else:
            fraction_words = None

        if fraction_words is not None:
            if whole == 0:
                return fraction_words
            whole_words = feminine_genitive(whole)
            whole_form = "целой" if whole % 10 == 1 and whole % 100 != 11 else "целых"
            return f"{whole_words} {whole_form} {fraction_words}"

        whole_words = feminine_genitive(whole)
        whole_form = "целой" if whole % 10 == 1 and whole % 100 != 11 else "целых"
        fraction_words = genitive(fraction_value)

        denom = {
            1: "десятых",
            2: "сотых",
            3: "тысячных",
            4: "десятитысячных",
            5: "стотысячных",
            6: "миллионных",
        }.get(len(fraction), "долей")

        return f"{whole_words} {whole_form} {fraction_words} {denom}"

    def decimal_range_repl(m):
        a = decimal_range_value(m.group(1))
        b = decimal_range_value(m.group(2))
        scale = m.group(3).lower()

        singular_scale = {
            "миллион": "миллиона",
            "миллионов": "миллиона",
            "миллиарда": "миллиарда",
            "миллиардов": "миллиарда",
            "тысяч": "тысячи",
        }
        plural_scale = {
            "миллион": "миллионов",
            "миллиона": "миллионов",
            "миллионов": "миллионов",
            "миллиарда": "миллиардов",
            "миллиардов": "миллиардов",
            "тысяч": "тысяч",
        }

        upper = m.group(2)
        _, upper_fraction = re.split(r"[,.]", upper)
        upper_whole = int(re.split(r"[,.]", upper)[0])

        is_half_with_whole = (
            int(upper_fraction) * 2 == 10 ** len(upper_fraction)
            and upper_whole >= 1
        ) or (
            int(upper_fraction) * 4 == 3 * (10 ** len(upper_fraction))
            and upper_whole >= 1
        )

        scale_map = (
            plural_scale
            if is_half_with_whole or b == "полутора"
            else singular_scale
        )
        scale = scale_map.get(scale, scale)

        return f"от {a} до {b} {scale}"


    # Диапазоны «от ... до ...» перед обработкой отдельных чисел.
    def from_to_repl(m):
        a = number_value(m.group(1))
        b = number_value(m.group(2))
        scale = m.group(3)
        return f"от {genitive(a)} до {genitive(b)} {scale}"

    result = re.sub(
        r"(?<!\w)от\s+(\d+)\s+до\s+(\d+)\s+"
        r"(миллионов|миллиарда|миллиардов|тысяч)\b",
        from_to_repl, result, flags=re.IGNORECASE
    )

    # Дробные диапазоны с единицами измерения.
    def decimal_measured_range_repl(m):
        a = decimal_range_value(m.group(1))
        b = decimal_range_value(m.group(2))
        unit = {
            "км/с": "километров в секунду",
            "м/с": "метров в секунду",
            "км": "километров",
            "м": "метров",
            "кг": "килограммов",
            "километров": "километров",
            "метров": "метров",
            "градусов": "градусов",
            "процентов": "процентов",
        }.get(m.group(3).lower(), m.group(3))
        return f"от {a} до {b} {unit}"

    result = re.sub(
        r"(?i)(?<!\w)от\s+(\d+[,.]\d+)\s+до\s+(\d+[,.]\d+)\s+"
        r"(километров|метров|градусов|процентов|км/с|м/с|км|м|кг)\b",
        decimal_measured_range_repl,
        result,
    )

    # Обычные диапазоны «от ... до ...» с единицами измерения.
    def measured_range_repl(m):
        a = number_value(m.group(1))
        b = number_value(m.group(2))
        unit = m.group(3)
        return f"от {genitive(a)} до {genitive(b)} {unit}"

    result = re.sub(
        r"(?i)(?<!\w)от\s+((?:минус\s+)?\d+)\s+до\s+((?:минус\s+)?\d+)\s+(градусов Цельсия|километров в секунду|километров|градусов|метров|процентов|км/с|км)\b",
        measured_range_repl,
        result,
    )

    # Диапазоны через тире с единицами измерения.
    def dash_measured_range_repl(m):
        a = number_value(m.group(1))
        b = number_value(m.group(2))
        unit = m.group(3)
        return f"от {genitive(a)} до {genitive(b)} {unit}"

    result = re.sub(
        r"(?i)(?<!\w)(\d+)\s*[–—]\s*(\d+)\s+"
        r"(градусов Цельсия|километров в секунду|километров|градусов|метров|процентов)\b",
        dash_measured_range_repl,
        result,
    )

    # Десятичные числа: правильное склонение целой части.
    def decimal_repl(m):
        whole = int(m.group(1))
        fraction = m.group(2)
        tail = m.group(3) or ""

        if fraction == "5":
            if re.match(r"\s+миллион(?:а|ов)\b", tail, re.IGNORECASE):
                if whole == 0:
                    return "полмиллиона"
                if whole == 1:
                    return "полтора миллиона"
                words = cardinal(whole)
                scale = "миллиона" if whole % 10 in (1, 2, 3, 4) and whole % 100 not in (11, 12, 13, 14) else "миллионов"
                return f"{words} с половиной {scale}"

            if re.match(r"\s+миллиард(?:а|ов)\b", tail, re.IGNORECASE):
                if whole == 0:
                    return "полмиллиарда"
                if whole == 1:
                    return "полтора миллиарда"
                words = cardinal(whole)
                scale = plural_form(
                    whole,
                    ("миллиард", "миллиарда", "миллиардов")
                )
                return f"{words} с половиной {scale}"

            if re.match(r"\s+тысяч(?:и|а)?\b", tail, re.IGNORECASE):
                if whole == 0:
                    return "полтысячи"
                if whole == 1:
                    return "полторы тысячи"
                if whole == 2:
                    return "две с половиной тысячи"
                words = cardinal(whole)
                if words.endswith("один"):
                    words = words[:-4] + "одна"
                elif words.endswith("два"):
                    words = words[:-3] + "две"
                last = whole % 10
                last_two = whole % 100
                if last == 1 and last_two != 11:
                    scale = "тысяча"
                elif last in (2, 3, 4) and last_two not in (12, 13, 14):
                    scale = "тысячи"
                else:
                    scale = "тысяч"
                return f"{words} с половиной {scale}"

        # Дробные миллионы и миллиарды произносим полным числом.
        scale_match = re.match(
            r"\s+(миллион(?:а|ов)|миллиард(?:а|ов))\b",
            tail,
            re.IGNORECASE
        )
        if scale_match and len(fraction) <= 9:
            scale_word = scale_match.group(1).lower()
            scale_value = 1_000_000 if scale_word.startswith("миллион") else 1_000_000_000
            denominator = 10 ** len(fraction)
            remainder = int(fraction) * scale_value
            if remainder % denominator == 0:
                total = whole * scale_value + remainder // denominator
                return cardinal(total)

        fraction_value = int(fraction)
        last = fraction_value % 10
        last_two = fraction_value % 100

        denom_map = {
            1: ("десятая", "десятых"),
            2: ("сотая", "сотых"),
            3: ("тысячная", "тысячных"),
            4: ("десятитысячная", "десятитысячных"),
            5: ("стотысячная", "стотысячных"),
            6: ("миллионная", "миллионных"),
        }
        forms = denom_map.get(len(fraction))
        if forms:
            denom = forms[0] if last == 1 and last_two != 11 else forms[1]
        else:
            denom = "долей"

        whole_words = cardinal(whole)
        if whole % 10 == 1 and whole % 100 != 11:
            whole_words = whole_words[:-4] + "одна" if whole_words.endswith("один") else whole_words
            whole_form = "целая"
        else:
            if whole % 10 == 2 and whole % 100 != 12:
                whole_words = whole_words[:-3] + "две" if whole_words.endswith("два") else whole_words
            whole_form = "целых"

        if fraction_value * 4 == 10 ** len(fraction):
            if whole == 0:
                return "одна четверть" + tail
            return f"{whole_words} {whole_form} одной четверти{tail}"

        if fraction_value * 4 == 3 * (10 ** len(fraction)):
            if whole == 0:
                return "три четверти" + tail
            return f"{whole_words} {whole_form} три четверти{tail}"

        if fraction == "5" and not tail.strip():
            if whole == 0:
                return "половина"
            if whole == 1:
                return "полтора"
            return f"{cardinal(whole)} с половиной"

        fraction_words = cardinal(int(fraction))
        if fraction_value % 10 == 1 and fraction_value % 100 != 11:
            if fraction_words.endswith("один"):
                fraction_words = fraction_words[:-4] + "одна"

        return f"{whole_words} {whole_form} {fraction_words} {denom}{tail}"

    result = re.sub(
        r"(?<!\w)от\s+(\d+[,.]\d+)\s+до\s+(\d+[,.]\d+)\s+"
        r"(миллионов|миллиона|миллиарда|миллиардов|тысяч|тысячи)\b",
        decimal_range_repl,
        result,
        flags=re.IGNORECASE
    )

    result = re.sub(
        r"(?<!\w)(\d+)[,.](\d+)(\s+(?:миллионов|миллиона|миллиардов|миллиарда|тысячи|тысяча|тысяч))?",
        decimal_repl, result, flags=re.IGNORECASE
    )


    # Годы: порядковые формы вместо обычных количественных.
    def ordinal_tail(n, case):
        forms = {
            1: ("первый", "первого", "первом", "первому"),
            2: ("второй", "второго", "втором", "второму"),
            3: ("третий", "третьего", "третьем", "третьему"),
            4: ("четвёртый", "четвёртого", "четвёртом", "четвёртому"),
            5: ("пятый", "пятого", "пятом", "пятому"),
            6: ("шестой", "шестого", "шестом", "шестому"),
            7: ("седьмой", "седьмого", "седьмом", "седьмому"),
            8: ("восьмой", "восьмого", "восьмом", "восьмому"),
            9: ("девятый", "девятого", "девятом", "девятому"),
            10: ("десятый", "десятого", "десятом", "десятому"),
            11: ("одиннадцатый", "одиннадцатого", "одиннадцатом", "одиннадцатому"),
            12: ("двенадцатый", "двенадцатого", "двенадцатом", "двенадцатому"),
            13: ("тринадцатый", "тринадцатого", "тринадцатом", "тринадцатому"),
            14: ("четырнадцатый", "четырнадцатого", "четырнадцатом", "четырнадцатому"),
            15: ("пятнадцатый", "пятнадцатого", "пятнадцатом", "пятнадцатому"),
            16: ("шестнадцатый", "шестнадцатого", "шестнадцатом", "шестнадцатому"),
            17: ("семнадцатый", "семнадцатого", "семнадцатом", "семнадцатому"),
            18: ("восемнадцатый", "восемнадцатого", "восемнадцатом", "восемнадцатому"),
            19: ("девятнадцатый", "девятнадцатого", "девятнадцатом", "девятнадцатому"),
        }
        tens = {
            20: ("двадцатый", "двадцатого", "двадцатом", "двадцатому"),
            30: ("тридцатый", "тридцатого", "тридцатом", "тридцатому"),
            40: ("сороковой", "сорокового", "сороковом", "сороковому"),
            50: ("пятидесятый", "пятидесятого", "пятидесятом", "пятидесятому"),
            60: ("шестидесятый", "шестидесятого", "шестидесятом", "шестидесятому"),
            70: ("семидесятый", "семидесятого", "семидесятом", "семидесятому"),
            80: ("восьмидесятый", "восьмидесятого", "восьмидесятом", "восьмидесятому"),
            90: ("девяностый", "девяностого", "девяностом", "девяностому"),
        }
        hundreds = {
            100: ("сотый", "сотого", "сотом", "сотому"),
            200: ("двухсотый", "двухсотого", "двухсотом", "двухсотому"),
            300: ("трёхсотый", "трёхсотого", "трёхсотом", "трёхсотому"),
            400: ("четырёхсотый", "четырёхсотого", "четырёхсотом", "четырёхсотому"),
            500: ("пятисотый", "пятисотого", "пятисотом", "пятисотому"),
            600: ("шестисотый", "шестисотого", "шестисотом", "шестисотому"),
            700: ("семисотый", "семисотого", "семисотом", "семисотому"),
            800: ("восьмисотый", "восьмисотого", "восьмисотом", "восьмисотому"),
            900: ("девятисотый", "девятисотого", "девятисотом", "девятисотому"),
        }
        idx = {"nom": 0, "gen": 1, "prep": 2, "dat": 3}[case]

        if n in forms:
            return forms[n][idx]
        if n in tens:
            return tens[n][idx]
        if n in hundreds:
            return hundreds[n][idx]
        if n < 100:
            base = (n // 10) * 10
            return cardinal(base) + " " + ordinal_tail(n % 10, case)
        if n < 1000:
            base = (n // 100) * 100
            return cardinal(base) + " " + ordinal_tail(n % 100, case)
        return cardinal(n)

    def year_words(year, case):
        special = {
            1000: ("тысячный", "тысячного", "тысячном", "тысячному"),
            2000: ("двухтысячный", "двухтысячного", "двухтысячном", "двухтысячному"),
        }
        idx = {"nom": 0, "gen": 1, "prep": 2, "dat": 3}[case]

        if year in special:
            return special[year][idx]
        if 1000 < year < 2000:
            return "тысяча " + ordinal_tail(year - 1000, case)
        if 2000 < year < 2100:
            return "две тысячи " + ordinal_tail(year - 2000, case)
        return None

    def year_repl(m):
        year = int(m.group(1))
        suffix = m.group(3)
        if suffix == "год":
            case = "nom"
        elif suffix == "года":
            case = "gen"
        else:
            before = result[:m.start()]
            case = "dat" if re.search(r"\b(?:к|по)\s*$", before, re.IGNORECASE) else "prep"

        words = year_words(year, case)
        if words is None:
            return m.group(0)
        return words + m.group(2) + suffix

    result = re.sub(
        r"(?<!\w)((?:1\d{3}|20\d{2}))(\s+)(год|года|году)\b",
        year_repl,
        result
    )


    # Века и столетия: арабские и римские числа.
    def century_case(suffix):
        return {
            "век": "nom",
            "века": "gen",
            "веке": "prep",
            "столетие": "nom",
            "столетия": "gen",
            "столетии": "prep",
        }[suffix.lower()]

    def century_repl(m):
        number = int(m.group(1))
        suffix = m.group(3)
        if not 1 <= number <= 99:
            return m.group(0)
        words = ordinal_tail(number, century_case(suffix))
        return words + m.group(2) + suffix

    result = re.sub(
        r"(?<!\w)(\d{1,2})(\s+)(век|века|веке|столетие|столетия|столетии)\b",
        century_repl,
        result,
        flags=re.IGNORECASE
    )

    def roman_value(raw):
        values = {
            "I": 1, "V": 5, "X": 10,
            "L": 50, "C": 100, "D": 500, "M": 1000
        }
        total = 0
        previous = 0
        for char in reversed(raw.upper()):
            value = values[char]
            if value < previous:
                total -= value
            else:
                total += value
                previous = value
        return total

    def roman_century_repl(m):
        number = roman_value(m.group(1))
        suffix = m.group(3)
        if not 1 <= number <= 99:
            return m.group(0)
        words = ordinal_tail(number, century_case(suffix))
        return words + m.group(2) + suffix

    result = re.sub(
        r"(?<![A-Za-zА-Яа-я])([IVXLCDM]+)(\s+)(век|века|веке|столетие|столетия|столетии)\b",
        roman_century_repl,
        result,
        flags=re.IGNORECASE
    )

    # Целые числа, в том числе с пробелами между разрядами.
    def integer_repl(m):
        raw = m.group(0)
        return cardinal(number_value(raw))

    result = re.sub(
        r"(?<![\w])\d{1,3}(?:[ \u00a0]\d{3})+(?!\w)|(?<![\w\d])\d+(?!\w)",
        integer_repl, result
    )

    return re.sub(r"\s+", " ", result).strip()


TTS_ENABLED = os.environ.get("TTS_ENABLED", "1").strip().lower() not in ("0", "false", "no", "off")


class Handler(BaseHTTPRequestHandler):

    def send_json(self, status, data, headers=None):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def auth_token(self):
        from http.cookies import SimpleCookie
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
            return cookie["deadpool_session"].value if "deadpool_session" in cookie else None
        except Exception:
            return None

    def auth_cookie(self, token, clear=False):
        secure = self.headers.get("X-Forwarded-Proto", "").lower() == "https"
        value = (
            "deadpool_session=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"
            if clear else
            f"deadpool_session={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000"
        )
        if secure:
            value += "; Secure"
        return value

    def auth_origin_ok(self):
        origin = self.headers.get("Origin")
        if not origin:
            return True
        from urllib.parse import urlsplit
        try:
            return urlsplit(origin).netloc.lower() == self.headers.get("Host", "").lower()
        except Exception:
            return False

    def auth_request_data(self):
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > 16000:
            raise ValueError("invalid_request_size")
        data = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("invalid_json")
        return data

    def handle_auth_post(self):
        if not self.auth_origin_ok():
            self.send_json(403, {"error": "Origin rejected"})
            return

        try:
            data = self.auth_request_data()
            email = data.get("email", "")
            password = data.get("password", "")

            if not isinstance(email, str) or not isinstance(password, str):
                raise ValueError("invalid_input")

            if self.path == "/api/auth/register":
                user = register_user(email, password)
                token = create_session(user["id"])
                self.send_json(
                    201, {"ok": True, "user": user},
                    {"Set-Cookie": self.auth_cookie(token)}
                )
                return

            if self.path == "/api/auth/login":
                user = authenticate_user(email, password)
                if not user:
                    self.send_json(401, {"error": "Invalid email or password"})
                    return
                token = create_session(user["id"])
                self.send_json(
                    200, {"ok": True, "user": user},
                    {"Set-Cookie": self.auth_cookie(token)}
                )
                return

        except ValueError as exc:
            reason = str(exc)
            messages = {
                "invalid_email": "Invalid email",
                "invalid_password": "Password must contain 10–128 characters",
                "email_exists": "An account with this email already exists",
                "invalid_request_size": "Invalid request size",
                "invalid_input": "Invalid input",
            }
            status = 409 if reason == "email_exists" else 400
            self.send_json(status, {"error": messages.get(reason, "Invalid request")})
            return
        except (json.JSONDecodeError, UnicodeDecodeError):
            self.send_json(400, {"error": "Invalid JSON"})
            return
        except Exception as exc:
            print(f"[AUTH] {type(exc).__name__}: {exc}", flush=True)
            self.send_json(500, {"error": "Authentication error"})
            return

    def handle_auth_logout(self):
        token = self.auth_token()
        revoke_session(token)
        self.send_json(
            200, {"ok": True},
            {"Set-Cookie": self.auth_cookie("", clear=True)}
        )

    def do_GET(self):

        if self.path == "/api/feedback/me":
            user = get_session_user(self.auth_token())
            if not user:
                self.send_json(401, {"error": "Authentication required"})
                return
            try:
                self.send_json(200, get_user_feedback(user["id"]))
            except Exception as exc:
                print(f"[FEEDBACK ME] {type(exc).__name__}", flush=True)
                self.send_json(500, {"error": "Could not load feedback"})
            return

        if self.path == "/api/owner/feedback":
            user = get_session_user(self.auth_token())
            if not user:
                self.send_json(401, {"error": "Authentication required"})
                return
            if user.get("role") != "owner":
                self.send_json(403, {"error": "Owner access required"})
                return
            try:
                self.send_json(200, {"feedback": get_owner_feedback()})
            except Exception as exc:
                print(f"[OWNER FEEDBACK] {type(exc).__name__}", flush=True)
                self.send_json(500, {"error": "Could not load feedback"})
            return
        if self.path == "/api/chats":
            user = get_session_user(self.auth_token())
            if not user:
                self.send_json(401, {"error": "Authentication required"})
                return
            try:
                self.send_json(200, {"chats": get_user_chats(user["id"])})
            except Exception:
                self.send_json(500, {"error": "Could not load chats"})
            return
        if self.path == "/api/auth/me":
            user = get_session_user(self.auth_token())
            self.send_json(200, {"user": user})
            return

        if self.path == "/api/plans":
            self.send_json(200, {"plans": PLAN_CATALOG})
            return

        if self.path == "/api/subscription":
            user = get_session_user(self.auth_token())
            if not user:
                self.send_json(401, {"error": "Authentication required"})
                return
            try:
                self.send_json(200, {"subscription": get_subscription(user["id"])})
            except Exception as exc:
                print(f"[SUBSCRIPTION] ERROR: {type(exc).__name__}", flush=True)
                self.send_json(500, {"error": "Could not load subscription"})
            return

        if self.path == "/api/owner/analytics":
            user = get_session_user(self.auth_token())
            if not user:
                self.send_json(401, {"error": "Authentication required"})
                return
            if user.get("role") != "owner":
                self.send_json(403, {"error": "Owner access required"})
                return
            try:
                self.send_json(200, {"analytics": get_owner_analytics()})
            except Exception as exc:
                print(f"[OWNER ANALYTICS] {type(exc).__name__}", flush=True)
                self.send_json(500, {"error": "Could not load analytics"})
            return

        if self.path == "/api/owner/stats":
            user = get_session_user(self.auth_token())
            if not user:
                self.send_json(401, {"error": "Authentication required"})
                return
            if user.get("role") != "owner":
                self.send_json(403, {"error": "Owner access required"})
                return
            try:
                self.send_json(200, {"stats": get_owner_stats()})
            except Exception as exc:
                print(f"[OWNER STATS] ERROR: {type(exc).__name__}", flush=True)
                self.send_json(500, {"error": "Could not load owner statistics"})
            return

        if self.path == "/health":
            self.send_json(200, {
                "status": "ok",
                "project": "DEADPOOL by Arthur AI"
            })
            return

        if self.path == "/":
            if not HTML_FILE.exists():
                self.send_error(404, "index.html not found")
                return

            body = HTML_FILE.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
            self.send_header("Pragma", "no-cache")
            self.send_header("Expires", "0")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if re.fullmatch(r"/voice/[0-9a-f]{32}\.mp3", self.path):
            from tts import OUTPUT_DIR
            filename = self.path.rsplit("/", 1)[-1]
            audio_file = OUTPUT_DIR / filename

            if not audio_file.is_file():
                self.send_error(404)
                return

            body = audio_file.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "audio/mpeg")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return

        self.send_error(404)

    def handle_tts(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 20000:
                self.send_json(400, {"error": "Invalid request size"})
                return

            data = json.loads(self.rfile.read(length))
            text = str(data.get("text", "")).strip()

            if not text or len(text) > 4000:
                self.send_json(400, {"error": "Invalid text"})
                return

            if not TTS_ENABLED:
                self.send_json(503, {"error": "Voice generation is disabled"})
                return

            from tts import synthesize_to_wav_bytes
            audio = synthesize_to_wav_bytes(text)

            self.send_json(200, {
                "audio_data": base64.b64encode(audio).decode("ascii"),
                "audio_mime": "audio/wav"
            })

        except (ValueError, json.JSONDecodeError):
            self.send_json(400, {"error": "Invalid JSON"})
        except Exception as exc:
            print(f"[WEB] TTS error: {type(exc).__name__}", flush=True)
            self.send_json(500, {"error": "Voice generation failed"})

    # DEADPOOL_STREAM_V1
    def handle_chat_stream(self):
        import asyncio
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if size <= 0 or size > 2 * 1024 * 1024:
                self.send_json(400, {"error": "Invalid request size"})
                return
            data = json.loads(self.rfile.read(size).decode("utf-8"))
            message = data.get("message", "")
            if not isinstance(message, str):
                self.send_json(400, {"error": "Invalid message"})
                return
            message = message.strip()
            history = data.get("history") or []
            if not isinstance(history, list): history = []
            clean = []
            for item in history[-20:]:
                if (isinstance(item, dict)
                    and item.get("role") in ("user", "assistant")
                    and isinstance(item.get("content"), str)):
                    clean.append({
                        "role": item["role"], "content": item["content"][:4000]
                    })
            image_data, image_mime = data.get("image_data"), data.get("image_mime")
            if not message and not image_data:
                self.send_json(400, {"error": "Message is empty"})
                return
            if image_data:
                if (not isinstance(image_data, str) or len(image_data) > 1500000
                    or image_mime not in ("image/jpeg", "image/png", "image/webp")):
                    self.send_json(400, {"error": "Invalid image"})
                    return
                try:
                    decoded = base64.b64decode(image_data, validate=True)
                except (ValueError, binascii.Error):
                    self.send_json(400, {"error": "Invalid image data"})
                    return
                valid = {
                    "image/jpeg": decoded.startswith(b"\xff\xd8\xff"),
                    "image/png": decoded.startswith(b"\x89PNG\r\n\x1a\n"),
                    "image/webp": (len(decoded) >= 12 and decoded[:4] == b"RIFF"
                                   and decoded[8:12] == b"WEBP"),
                }
                if not valid.get(image_mime, False):
                    self.send_json(400, {"error": "Image signature mismatch"})
                    return
            analytics_user = get_session_user(self.auth_token())
            analytics_user_id = analytics_user["id"] if analytics_user else None
            analytics_category = classify_analytics_category(
                message, bool(image_data)
            )

            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-transform")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True

            async def pump():
                from ai import stream_reply

                events = asyncio.Queue()
                phrases = asyncio.Queue()

                async def speak_worker():
                    while True:
                        item = await phrases.get()
                        if item is None:
                            break
                        if not TTS_ENABLED:
                            continue

                        from tts import synthesize_to_wav_bytes
                        phrase, queued_at = item
                        worker_started = time.perf_counter()
                        print(
                            f"[STREAM TTS] queue_wait="
                            f"{worker_started - queued_at:.2f}s "
                            f"chars={len(phrase)}",
                            flush=True
                        )
                        try:
                            wav = await asyncio.to_thread(
                                synthesize_to_wav_bytes, prepare_speech_text(phrase)
                            )
                            print(
                                f"[STREAM TTS] audio_ready="
                                f"{time.perf_counter() - worker_started:.2f}s",
                                flush=True
                            )
                            await events.put({
                                "type": "audio",
                                "data": base64.b64encode(wav).decode("ascii")
                            })
                        except Exception as exc:
                            import traceback
                            from datetime import datetime
                            log_dir = Path(__file__).parent / 'logs'
                            log_dir.mkdir(exist_ok=True)
                            with (log_dir / 'stream_tts_errors.log').open('a', encoding='utf-8') as log:
                                log.write('\n========== STREAM TTS ERROR ==========\n')
                                log.write(f'Время: {datetime.now().isoformat()}\n')
                                log.write(f'Фраза: {phrase!r}\n')
                                log.write(traceback.format_exc())
                            print(f'[STREAM TTS] {type(exc).__name__}: {exc}', flush=True)
                            await events.put({'type': 'audio_error'})
                async def produce():
                    worker = asyncio.create_task(speak_worker())
                    buffer = ""
                    pending_speech = ""
                    first_speech_sent = False
                    failure = None
                    try:
                        async for token in stream_reply(
                            message,
                            history=clean,
                            language=data.get("language", "ru"),
                            image_data=image_data,
                            image_mime=image_mime
                        ):
                            await events.put({"type": "text", "text": token})
                            buffer += token

                            # Обрабатываем законченные предложения.
                            while True:
                                match = re.search(r"(?<=[.!?…])\s+", buffer)
                                if not match:
                                    break

                                sentence = buffer[:match.end()].strip()
                                buffer = buffer[match.end():]
                                pending_speech = (
                                    pending_speech + " " + sentence
                                ).strip()

                                # Длинные фразы делим по естественным границам.
                                while len(pending_speech) > 110:
                                    cut = max(
                                        pending_speech.rfind(mark, 65, 90)
                                        for mark in (" ", ",", ";", ":")
                                    )
                                    if cut < 55:
                                        cut = pending_speech.rfind(" ", 45, 110)
                                    if cut < 55:
                                        break

                                    phrase = pending_speech[:cut].strip()
                                    pending_speech = pending_speech[cut:].strip()

                                    if phrase and any(ch.isalnum() for ch in phrase):
                                        await phrases.put((phrase, time.perf_counter()))
                                        first_speech_sent = True

                                target = 85 if first_speech_sent else 25

                                if target <= len(pending_speech) <= 110:
                                    phrase = pending_speech
                                    pending_speech = ""

                                    if any(ch.isalnum() for ch in phrase):
                                        await phrases.put((phrase, time.perf_counter()))
                                        first_speech_sent = True

                            # Длинное предложение не заставляем ждать точку.
                            if len(buffer) >= 110:
                                pending_speech = (
                                    pending_speech + " " + buffer
                                ).strip()
                                buffer = ""

                                while len(pending_speech) > 110:
                                    cut = max(
                                        pending_speech.rfind(mark, 65, 90)
                                        for mark in (" ", ",", ";", ":")
                                    )
                                    if cut < 55:
                                        cut = pending_speech.rfind(" ", 45, 110)
                                    if cut < 55:
                                        break

                                    phrase = pending_speech[:cut].strip()
                                    pending_speech = pending_speech[cut:].strip()

                                    if phrase and any(ch.isalnum() for ch in phrase):
                                        await phrases.put((phrase, time.perf_counter()))
                                        first_speech_sent = True

                        try:
                            record_analytics_event(
                                analytics_user_id, analytics_category
                            )
                        except Exception as analytics_exc:
                            print(
                                f"[ANALYTICS] {type(analytics_exc).__name__}",
                                flush=True
                            )

                        # Отправляем остаток после завершения генерации.
                        tail = (pending_speech + " " + buffer).strip()

                        while len(tail) > 110:
                            cut = max(
                                tail.rfind(mark, 65, 90)
                                for mark in (" ", ",", ";", ":")
                            )

                            if cut < 55:
                                cut = tail.rfind(" ", 45, 110)

                            if cut < 55:
                                break

                            phrase = tail[:cut].strip()
                            tail = tail[cut:].strip()

                            if phrase and any(ch.isalnum() for ch in phrase):
                                await phrases.put((phrase, time.perf_counter()))
                                first_speech_sent = True

                        if tail and any(ch.isalnum() for ch in tail):
                            await phrases.put((tail, time.perf_counter()))
                    except Exception as exc:
                        failure = exc
                    finally:
                        if failure is None:
                            await events.put({"type": "text_done"})
                        await phrases.put(None)
                        await worker

                    if failure:
                        print(f"[STREAM AI] {type(failure).__name__}: {failure}")
                        await events.put({
                            "type": "error",
                            "error": str(failure)[:400]
                        })
                    else:
                        await events.put({"type": "audio_done"})
                    await events.put(None)

                producer = asyncio.create_task(produce())
                try:
                    while True:
                        event = await events.get()
                        if event is None:
                            break
                        packet = (
                            json.dumps(event, ensure_ascii=False) + "\n"
                        ).encode("utf-8")
                        self.wfile.write(packet)
                        self.wfile.flush()
                finally:
                    if not producer.done():
                        producer.cancel()
                    await asyncio.gather(producer, return_exceptions=True)

            asyncio.run(pump())
        except (BrokenPipeError, ConnectionResetError):
            print("[STREAM] Browser disconnected")
        except Exception as exc:
            print(f"[STREAM] {type(exc).__name__}: {exc}")
            try:
                packet = json.dumps({
                    "type": "error", "error": "Streaming request failed"
                }).encode("utf-8") + b"\n"
                self.wfile.write(packet)
                self.wfile.flush()
            except Exception:
                pass

    def do_POST(self):

        if self.path in (
            "/api/feedback/rating",
            "/api/feedback/suggestion"
        ):
            if not self.auth_origin_ok():
                self.send_json(403, {"error": "Invalid request origin"})
                return
            user = get_session_user(self.auth_token())
            if not user:
                self.send_json(401, {"error": "Authentication required"})
                return
            try:
                data = self.auth_request_data()
                if self.path == "/api/feedback/rating":
                    rating = data.get("rating")
                    if type(rating) is not int or rating not in (-1, 1):
                        self.send_json(400, {"error": "Invalid rating"})
                        return
                    set_site_rating(user["id"], rating)
                    self.send_json(200, {"ok": True, "rating": rating})
                else:
                    suggestion = data.get("suggestion")
                    if not isinstance(suggestion, str):
                        self.send_json(400, {"error": "Invalid suggestion"})
                        return
                    save_site_suggestion(user["id"], suggestion)
                    self.send_json(200, {"ok": True})
            except ValueError as exc:
                reason = str(exc)
                status = 429 if reason == "suggestion_rate_limited" else 400
                self.send_json(status, {"error": reason})
            except Exception as exc:
                print(f"[FEEDBACK POST] {type(exc).__name__}", flush=True)
                self.send_json(500, {"error": "Could not save feedback"})
            return
        if self.path in ("/api/auth/register", "/api/auth/login"):
            self.handle_auth_post()
            return

        if self.path == "/api/auth/logout":
            self.handle_auth_logout()
            return

        if self.path == "/api/chat/stream":
            self.handle_chat_stream()
            return
        if self.path == "/api/tts":
            self.handle_tts()
            return

        if self.path in ("/api/chats/sync", "/api/chats/delete"):
            token = self.auth_token()
            user = get_session_user(token)
            if not user:
                print("[CHAT SYNC] Unauthorized request", flush=True)
                self.send_json(401, {"error": "Authentication required"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > 2_000_000:
                    self.send_json(400, {"error": "Invalid request size"})
                    return

                data = json.loads(
                    self.rfile.read(length).decode("utf-8")
                )

                if self.path == "/api/chats/sync":
                    items = data.get("chats")
                    count = len(items) if isinstance(items, list) else -1
                    print(
                        f"[CHAT SYNC] Received user_id={user['id']} chats={count}",
                        flush=True
                    )
                    save_user_chats(user["id"], items)
                    print("[CHAT SYNC] Saved successfully", flush=True)
                    self.send_json(200, {"ok": True})
                else:
                    chat_id = data.get("chat_id")
                    if not isinstance(chat_id, str) or not chat_id:
                        self.send_json(400, {"error": "Invalid chat id"})
                        return
                    deleted = delete_user_chat(user["id"], chat_id)
                    self.send_json(200, {"ok": True, "deleted": deleted})

            except (ValueError, TypeError) as exc:
                print(f"[CHAT SYNC] Invalid data: {type(exc).__name__}: {exc}", flush=True)
                self.send_json(400, {"error": str(exc)})
            except Exception as exc:
                print(f"[CHAT SYNC] ERROR: {type(exc).__name__}: {exc}", flush=True)
                self.send_json(500, {"error": "Chat operation failed"})
            return

        if self.path != "/api/chat":
            self.send_error(404)
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 2_000_000:
                self.send_json(400, {"error": "Invalid request size"})
                return

            data = json.loads(self.rfile.read(length))
            message = str(data.get("message", "")).strip()
            history = data.get("history", [])
            language = str(data.get("language", "ru"))
            image_data = data.get("image_data")
            image_mime = data.get("image_mime")

            if not message and not image_data:
                self.send_json(400, {"error": "Message is empty"})
                return

            if image_data is not None:
                if not isinstance(image_data, str) or not isinstance(image_mime, str):
                    self.send_json(400, {"error": "Invalid image data"})
                    return

                if image_mime not in ("image/jpeg", "image/png", "image/webp"):
                    self.send_json(400, {"error": "Unsupported image type"})
                    return

                if len(image_data) > 1_650_000:
                    self.send_json(400, {"error": "Image is too large"})
                    return

                try:
                    decoded_image = base64.b64decode(image_data, validate=True)
                except (ValueError, binascii.Error):
                    self.send_json(400, {"error": "Invalid image encoding"})
                    return

                if not decoded_image or len(decoded_image) > 1_200_000:
                    self.send_json(400, {"error": "Image is too large or empty"})
                    return

                if image_mime == "image/jpeg":
                    valid_image = decoded_image.startswith(b"\xff\xd8\xff")
                elif image_mime == "image/png":
                    valid_image = decoded_image.startswith(b"\x89PNG\r\n\x1a\n")
                else:
                    valid_image = (
                        len(decoded_image) >= 12
                        and decoded_image[:4] == b"RIFF"
                        and decoded_image[8:12] == b"WEBP"
                    )

                if not valid_image:
                    self.send_json(400, {"error": "Image content does not match its type"})
                    return

            if not isinstance(history, list):
                history = []

            safe_history = []
            for item in history[-20:]:
                if not isinstance(item, dict):
                    continue
                role = item.get("role")
                content = item.get("content")
                if role in ("user", "assistant") and isinstance(content, str):
                    safe_history.append({
                        "role": role,
                        "content": content[:4000]
                    })

            reply = asyncio.run(
                generate_reply(
                    message[:4000],
                    safe_history,
                    language,
                    image_data=image_data,
                    image_mime=image_mime
                )
            )

            self.send_json(200, {"reply": reply})

        except (ValueError, json.JSONDecodeError):
            self.send_json(400, {"error": "Invalid JSON"})
        except Exception as exc:
            print(f"[WEB] Chat error: {type(exc).__name__}")
            self.send_json(500, {"error": "Internal server error"})

    def log_message(self, fmt, *args):
        print("[WEB]", fmt % args)


if __name__ == "__main__":
    init_db()
    init_chat_tables()
    init_subscription_tables()
    init_analytics_tables()
    init_feedback_tables()
    if TTS_ENABLED:
        print("[TTS] Предварительная загрузка Mat-TTS...", flush=True)
        try:
            from tts import _load_model
            _load_model()
            print("[TTS] Модель готова к работе.", flush=True)
        except Exception as exc:
            print(
                f"[TTS] Ошибка предварительной загрузки: "
                f"{type(exc).__name__}: {exc}",
                flush=True
            )
    else:
        print("[TTS] Отключён настройкой TTS_ENABLED=0.", flush=True)

    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "5000"))
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"DEADPOOL WEB запущен: http://{host}:{port}")
    print("Для остановки нажми Ctrl+C")
    server.serve_forever()
