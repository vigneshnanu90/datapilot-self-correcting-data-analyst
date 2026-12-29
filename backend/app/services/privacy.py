"""Decide what may leave the server. Everything that is not known to be harmless is withheld."""
import builtins
import re

PERSON = re.compile(
    r"(?i)(^|[^a-z])(e-?mail|phone|mobile|telephone|tel|fax|address|street|zip|postcode|postal|pin ?code|"
    r"customers?|clients?|consumers?|buyers?|shoppers?|members?|users?|persons?|people|patients?|employees?|staff|"
    r"sales ?(person|man|woman|rep|agent)s?|cashiers?|agents?|managers?|contacts?|recipients?|"
    r"first ?names?|last ?names?|full ?names?|surnames?|usernames?|login|"
    r"birth|dob|age|gender|sex|religion|caste|salary|"
    r"ssn|aadhaar|aadhar|pan|passport|licen[cs]e|gst(in)?|vat|tax ?id|"
    r"cards?|iban|account|acct|upi|ifsc|cvv|ip|device|cookie|"
    r"orders? ?(id|no|number|ref)|invoices?|receipts?|transactions?|txn|bills?|tickets?|"
    r"ids?|uuid|guid|serial|imei|vin|latitude|longitude|lat|lng|lon|notes?|comments?|remarks?)($|[^a-z])")
BUSINESS = re.compile(
    r"(?i)^(product )?(category|categories|sub ?category|department|segment|brand|product|products|product ?name|item|item ?name|"
    r"sku ?name|line|product ?line|range|region|zone|area|territory|country|state|province|city|branch|store|outlet|warehouse|"
    r"channel|sales ?channel|platform|source|campaign|promotion|supplier|vendor|season|size|colou?r|type|status|"
    r"payment ?(method|mode|type)|ship(ping)? ?(mode|method)|currency|quarter|month|year|weekday|day)$")
MAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
LONG_NUMBER = re.compile(r"(?<!\w)\+?\d(?:[\s().-]?\d){7,}(?!\w)")
LINK = re.compile(r"(?i)\b(?:https?://|www\.)\S+")
SMALLEST_GROUP = 5

WORDS = frozenset("""
a an and any all are argument arguments as ascii at attribute be before between bool boolean both but by bytes call callable
can cannot codec column columns compare comparison concat contain contains convert converting could data dataframe
date datetime decimal decode dict dimension dimensions directory division does doubt dtype dtypes duplicate duplicates
element elements empty expected expression failed file first float for format found from function get given global got
group groupby groups has have head import in index indexer indexers indices infer input instance int integer integers into
invalid is it item iterable key keys keyword label labels length level levels like line list literal local lossless
match matches memory merge message method mismatch missing module more most multiple must name named names nan nat ndarray
no non none nonetype not null number numeric numpy object objects of on only open operand operation operator or order
out outside overflow parse parser parsing pandas path permission positional position range read readonly reindex reindexing
required requires result return same scalar sequence series set shape should single size slice sort specified str
string strings subscriptable supported such support syntax system than that the this time timestamp timezone to too truth
try tuple type types unable undefined unexpected unhashable unknown unpack unsupported use using valid value values was
were when where with without write wrong zero
""".split())
ERRORS = {n for n in dir(builtins) if n.endswith(("Error", "Exception", "Interrupt", "Exit"))} | {
    "ParserError", "EmptyDataError", "OutOfBoundsDatetime", "DateParseError", "MergeError", "InvalidIndexError",
    "UndefinedVariableError", "IntCastingNaNError", "SpecificationError", "ResultTooLarge", "DataError"}


def plain(header):
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", header)
    return re.sub(r"[_\-./\s]+", " ", text).strip()


def person_header(header):
    return bool(PERSON.search(plain(header)) or MAIL.search(header) or LONG_NUMBER.search(header))


def business_header(header):
    return bool(BUSINESS.match(plain(header))) and not person_header(header)


def person_value(value):
    return bool(MAIL.search(value) or LONG_NUMBER.search(value) or LINK.search(value))


def mask(text):
    """Contact data typed into a question is of no use for a calculation."""
    for pattern in (LINK, MAIL, LONG_NUMBER):
        text = pattern.sub("[removed]", text)
    return text


def diagnose(stderr, source, columns):
    """Error text can hold cell values, so only words that are already known to the Coder are kept."""
    lines = [x for x in stderr.strip().splitlines() if x.strip()]
    final = next((x for x in reversed(lines) if re.match(r"^[A-Za-z_][\w.]*(:|$)", x)), "")
    kind, _, message = final.partition(":")
    kind = kind.rsplit(".", 1)[-1]
    kind = kind if kind in ERRORS else "Error"
    numbers = re.findall(r'File "/in/analysis\.py", line (\d+)', stderr)
    where = f" in line {numbers[-1]}" if numbers else ""
    known = set(re.findall(r"\w+", source)) | {w for c in columns for w in re.findall(r"\w+", c)}
    kept = []
    for part in re.findall(r"\w+|[^\w\s]|\s+", message.strip()[:300]):
        if re.fullmatch(r"\w+", part):
            kept.append(part if part in known or part.lower() in WORDS and part.isascii() else "[value]")
        else:
            kept.append(" " if part.isspace() else part if part in "'\"()[]{},.:;=<>+-*/%_" else "")
    text = re.sub(r"(\[value\][\s.,:/-]*)+", "[value] ", "".join(kept)).strip()
    return f"{kind}{where}" + (f": {text}" if text else "")
