#!/usr/bin/env python3
"""
terms.py — Master Eye-Orthography -> Ear-Orthography Table for Piper TTS.

Edit quickly from any Pipulate Nix shell by typing:
    terms

Synced automatically to Honeybot via `nixops` / `publish`, and shared locally
by `imports/voice_synthesis.py` so every headline, article body, station break,
and workshop prompt pronounces terms identically.

HOW TO ADD A TERM:
  1. CASE_INSENSITIVE_TERMS: Domains & mixed-case terms ("SaaS", "SunPug.io").
  2. EXACT_CASE_TERMS      : All-caps acronyms ("SEO", "FOSS", "RAG", "DOM").
     (Both literal tables auto-sort longest-first, so plurals & domains always
     match before shorter prefixes regardless of line order.)
  3. REGEX_TERMS           : Parameterized patterns ($10K, 911 Optics, etc.).
"""

import re
import sys

# Words after "$10K" that keep plural "dollars" (vs. attributive "$10K Pre-Render Scam" -> "dollar").
_NON_ATTRIBUTIVE_FOLLOWERS = (
    r"(?:and|or|but|nor|vs\.?|versus|which|that|who|whom|whose|where|when|while|if|as|than"
    r"|in|of|for|to|from|at|on|by|with|without|into|over|under|per|through|across|between"
    r"|a|an|the|is|was|are|were|be|been|has|have|had|can|could|will|would|should|may|might"
    r"|more|less|each|apiece|worth|away|back|up|down|out|off|today|now|here|there|alone|total|flat)\b"
)

# 1. Parameterized / Context-Sensitive Rules (evaluated in exact listed order)
REGEX_TERMS = (
    # Tilde approximation (~10, ~0.38%, ~$10K/mo -> "approximately ..."; spares HEAD~1, /~user, ~~strike~~)
    (re.compile(r"(?<![A-Za-z0-9_/.~-])~\s*(?=\$?\d)"), "approximately "),
    # Currency + /mo or /month ($10K/mo, $2.5M/month, $10,000/mo)
    (re.compile(r"\$(\d[\d,]*(?:\.\d+)?)\s*[kK]\s*/\s*mo(?:nth)?\b"), r"\1 thousand dollars a month"),
    (re.compile(r"\$(\d[\d,]*(?:\.\d+)?)\s*[mM]\s*/\s*mo(?:nth)?\b"), r"\1 million dollars a month"),
    (re.compile(r"\$(\d[\d,]*(?:\.\d+)?)\s*[bB]\s*/\s*mo(?:nth)?\b"), r"\1 billion dollars a month"),
    (re.compile(r"\$(\d[\d,]*(?:\.\d+)?)\s*/\s*mo(?:nth)?\b"), r"\1 dollars a month"),
    # Hyphenated attributive currency ($10K-a-month, $10,000-a-month)
    (re.compile(r"\$(\d[\d,]*(?:\.\d+)?)\s*[kK]-(?=a\b|per\b|[A-Za-z])"), r"\1 thousand dollar "),
    (re.compile(r"\$(\d[\d,]*(?:\.\d+)?)-(?=a-month\b|per-month\b)"), r"\1 dollar "),
    # Trailing plus ($300M+, $10K+, $1B+)
    (re.compile(r"\$(\d[\d,]*(?:\.\d+)?)\s*[kK]\+"), r"\1 thousand dollars plus"),
    (re.compile(r"\$(\d[\d,]*(?:\.\d+)?)\s*[mM]\+"), r"\1 million dollars plus"),
    (re.compile(r"\$(\d[\d,]*(?:\.\d+)?)\s*[bB]\+"), r"\1 billion dollars plus"),
    # Attributive currency before a noun ("the $10K Pre-Render Scam" -> "10 thousand dollar")
    (
        re.compile(rf"\$(\d[\d,]*(?:\.\d+)?)\s*[kK]\b(?=\s+(?!{_NON_ATTRIBUTIVE_FOLLOWERS})[A-Za-z])"),
        r"\1 thousand dollar",
    ),
    (
        re.compile(rf"\$(\d[\d,]*(?:\.\d+)?)\s*[mM]\b(?=\s+(?!{_NON_ATTRIBUTIVE_FOLLOWERS})[A-Za-z])"),
        r"\1 million dollar",
    ),
    (
        re.compile(rf"\$(\d[\d,]*(?:\.\d+)?)\s*[bB]\b(?=\s+(?!{_NON_ATTRIBUTIVE_FOLLOWERS})[A-Za-z])"),
        r"\1 billion dollar",
    ),
    # Standalone / non-attributive currency ("I need $10K", "($10K)" -> "10 thousand dollars")
    (re.compile(r"\$(\d[\d,]*(?:\.\d+)?)\s*[kK]\b"), r"\1 thousand dollars"),
    (re.compile(r"\$(\d[\d,]*(?:\.\d+)?)\s*[mM]\b"), r"\1 million dollars"),
    (re.compile(r"\$(\d[\d,]*(?:\.\d+)?)\s*[bB]\b"), r"\1 billion dollars"),
    (re.compile(r"\$(\d[\d,]*(?:\.\d+)?)\b"), r"\1 dollars"),
    # SaaS: guard against "SaaS (Software as a Service)" double-expansion before expanding bare SaaS
    (re.compile(r"\bSaaS\b(?=\s*\(\s*Software as a Service)", re.IGNORECASE), "S A A S"),
    # 911 LLM Optics & emergency first-aid phrasing (never "nine hundred eleven")
    (re.compile(r"\b911_optics(?:_workflow)?(?:\.py)?\b", re.IGNORECASE), "nine eleven optics workflow"),
    (
        re.compile(
            r"\b911(?=\s+(?:LLM|L\s+L\s+M|Optics|demo|chat|in\s+(?:live\s+)?chat|emergency|first-aid|first\s+aid|audit|workflow|spectrometer)\b)",
            re.IGNORECASE,
        ),
        "nine eleven",
    ),
    # Numbered IETF RFCs, first-party Discord/ID doors, & MIME content-negotiation headers
    (re.compile(r"\bmikelev\.in/brain\.zip\b", re.IGNORECASE), "Mike L E V dot eye N slash brain dot zip"),
    (re.compile(r"\bmikelev\.in/book\.zip\b", re.IGNORECASE), "Mike L E V dot eye N slash book dot zip"),
    (re.compile(r"\bmikelev\.in/llms\.txt\b", re.IGNORECASE), "Mike L E V dot eye N slash L L M S dot text"),
    (re.compile(r"\bmikelev\.in/latest(?:/(?!\w)|\b)", re.IGNORECASE), "Mike L E V dot eye N slash latest"),
    (re.compile(r"\bmikelev\.in/discord/?\b", re.IGNORECASE), "Mike L E V dot eye N slash discord"),
    (re.compile(r"\b(mikelev\.in|sunpug\.io|pipulate\.com|qamy\.ai|npvg\.org|rfc9110\.org|rfc9111\.io)/tip/(\d+)(?:/(?![\w/])|(?![/\w]))", re.IGNORECASE), r"\1 slash tip slash \2"),
    (re.compile(r"\b(mikelev\.in|sunpug\.io|pipulate\.com|qamy\.ai|npvg\.org|rfc9110\.org|rfc9111\.io)/(tip|live|patronage|katas|stories|docs|prior-art|glossary|llms\.txt|brain\.zip|book\.zip|robots\.txt|(?:podcast|vodcast|sitemap|feed)\.xml)(?:/(?![\w/])|(?![/\w]))", re.IGNORECASE), r"\1 slash \2"),
    (re.compile(r"\bmikelev\.in/(\d+)/?\b", re.IGNORECASE), r"Mike L E V dot eye N slash \1"),
    (re.compile(r"\byoutube\.com/@?mikelevin/live(?:/(?![\w/])|(?![/\w]))", re.IGNORECASE), "YouTube dot com slash Mike Levin slash live"),
    (re.compile(r"\bD\s*(?:&amp;|&)\s*D\b", re.IGNORECASE), "D and D"),
    (re.compile(r"\bba-bing['\u2019]?s\b", re.IGNORECASE), "buh-bings"),
    (re.compile(r"\bba-bing\b", re.IGNORECASE), "buh-bing"),
    (re.compile(r"\bbing-ba['\u2019-]?ing\b", re.IGNORECASE), "bing-buh-ing"),
    (re.compile(r"\bbing-ba\b", re.IGNORECASE), "bing-buh"),
    (re.compile(r"""\bA\.I\.(?=\s|$|[),;:!?\-'"])"""), "A I"),
    (re.compile(r"\bc-suite\b", re.IGNORECASE), "C suite"),
    (re.compile(r"\bNein\s+Juan\s+Wan\b", re.IGNORECASE), "Nine Wahn Wahn"),
    (re.compile(r"\brfc9110\.org\b", re.IGNORECASE), "R F C 91 10 dot org"),
    (re.compile(r"\brfc9111\.io\b", re.IGNORECASE), "R F C 91 11 dot eye oh"),
    (re.compile(r"\bRFC[ -]?7231\b", re.IGNORECASE), "R F C 72 31"),
    (re.compile(r"\bRFC[ -]?7763\b", re.IGNORECASE), "R F C 77 63"),
    (re.compile(r"\bRFC[ -]?9110\b", re.IGNORECASE), "R F C 91 10"),
    (re.compile(r"\bRFC[ -]?9111\b", re.IGNORECASE), "R F C 91 11"),
    (re.compile(r"\bRFC[ -]?9112\b", re.IGNORECASE), "R F C 91 12"),
    (re.compile(r"\bRFC[ -]?9421\b", re.IGNORECASE), "R F C 94 21"),
    (re.compile(r"\btext/markdown\b", re.IGNORECASE), "text slash markdown"),
    (re.compile(r"\btext/html\b", re.IGNORECASE), "text slash H T M L"),
    # Special capitonyms & punctuation-bearing shorthands
    (re.compile(r"(?<![A-Za-z0-9_/:.-])/rant\b(?![/-])", re.IGNORECASE), "End rant"),
    (re.compile(r"\bcurl\s*\|\s*(less|bash|sh)\b", re.IGNORECASE), r"curl pipe \1"),
    (re.compile(r"\bcurl(\s+[^|\n]{1,90}?)\s*\|\s*(less|bash|sh)\b", re.IGNORECASE), r"curl\1 pipe \2"),
    (re.compile(r"(?<![A-Za-z0-9_])-fsSL\b"), "dash F S S L"),
    (re.compile(r"\byt(bluesky|discord|tweet|hero|yaml|pebble|title|desc|pin|feature|card|top|outro|reboot|say|ticker|app|vim|breaks|stage|watch|log|max|ping|roll|bell|status)\b(?!\.py\b)", re.IGNORECASE), r"Y T \1"),
    (re.compile(r"\bATProto\s+DID(s?)\b", re.IGNORECASE), r"A T Proto D I D\1"),
    (re.compile(r"\bdid:plc:", re.IGNORECASE), "D I D P L C "),
    (re.compile(r"\?src=([A-Za-z0-9_+.-]+)\b", re.IGNORECASE), r"query source equals \1"),
    (re.compile(r"\blocalhost:(\d{2,5})\b", re.IGNORECASE), r"localhost port \1"),
    (re.compile(r"\bdisplay\s+:(10|20)\.0\b", re.IGNORECASE), r"display \1"),
    (re.compile(r"(?<![\w:/.-]):(10|20)\.0\b"), r"display \1"),
    (re.compile(r"\bport\s+:(500[123]|4001)\b", re.IGNORECASE), r"port \1"),
    (re.compile(r"(?<![\w:/.-]):(500[123]|4001)\b"), r"port \1"),
    (re.compile(r"(?<![:\d])\b16:9\b(?![:\d])"), "sixteen by nine"),
    (re.compile(r"(?<![:\d])\b9:16\b(?![:\d])(?!\s*(?:a\.?m\.?|p\.?m\.?|EST|EDT|UTC)\b)", re.IGNORECASE), "nine by sixteen"),
    (re.compile(r"\bH\.?264\b", re.IGNORECASE), "H 264"),
    (re.compile(r"\bb1\.58\b", re.IGNORECASE), "B one point five eight"),
    (re.compile(r"(?<![\w.])@(?=(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\.py\b)"), "at "),
    (re.compile(r"\b(studio|stream|forest|logs|score|markov|common|sanitizer|server|core|file)\.py\b", re.IGNORECASE), r"\1 dot P Y"),
    (re.compile(r"\b(audio|article)izer\.py\b", re.IGNORECASE), r"\1-izer dot P Y"),
    (re.compile(r"\b(journal|context|robots|article)\.txt\b", re.IGNORECASE), r"\1 dot text"),
    (re.compile(r"\b(podcast|sitemap|feed)\.xml\b", re.IGNORECASE), r"\1 dot X M L"),
    (re.compile(r"\b(Perplexity|Google|Amazon|Yandex|Apple|Petal|Bing)Bot\b", re.IGNORECASE), r"\1 Bot"),
    (re.compile(r"\bR[eé]coltes\s+et\s+Semailles\b", re.IGNORECASE), "Ray-kolt ay Suh-my"),
    (re.compile(r"\ba\.k\.a\.(?=\s|$|[),;:])", re.IGNORECASE), "A K A"),
    (re.compile(r"\ba\.k\.a\b", re.IGNORECASE), "A K A"),
    (re.compile(r"\*{0,2}\bTL;DR\b\*{0,2}\s*[:.]?", re.IGNORECASE), "T L D R:"),
    (re.compile(r"(?<!Reverse )\bPolish\b(?!\s+notation\b)"), "polish"),
    (re.compile(r"\bWeb\s+1\.0\b", re.IGNORECASE), "Web one point oh"),
    (re.compile(r"\bWeb\s+2\.0\b", re.IGNORECASE), "Web two point oh"),
    (re.compile(r"\bWeb\s+3\.0\b", re.IGNORECASE), "Web three point oh"),
    (re.compile(r"\bSHA-?256\b", re.IGNORECASE), "S H A 256"),
    (re.compile(r"\b(?:Neovim|nvim)\b", re.IGNORECASE), "Neo vim"),
    # D3.js versioned bundles & sub-modules (d3.v7.min.js, d3.v7.js, d3.v7, d3-force, d3-zoom)
    (re.compile(r"\bd3\.v(\d+)\.min\.js\b", re.IGNORECASE), r"D 3 version \1 dot min dot J S"),
    (re.compile(r"\bd3\.v(\d+)\.js\b", re.IGNORECASE), r"D 3 version \1 dot J S"),
    (re.compile(r"\bd3\.v(\d+)\b", re.IGNORECASE), r"D 3 version \1"),
    (re.compile(r"\bd3-([a-z]{2,})\b", re.IGNORECASE), r"D 3 \1"),
    # Operation GKAAUAH: expand "Piper TTS" / "piper-tts" and bare "TTS" / "CDN" / "NPC" / "FOSS" / "FSF" / "NIC" / "VM" unless already glossed
    (re.compile(r"\bPiper[- \t]+TTS\b", re.IGNORECASE), "Piper Text to Speech"),
    (re.compile(r"\bTTS\b(?=\s*\(\s*text to speech)", re.IGNORECASE), "T T S"),
    (re.compile(r"\bCDN\b(?=\s*(?:\(\s*Content Distribution Network|means\s+Content Distribution Network))", re.IGNORECASE), "C D N"),
    (re.compile(r"\bNPCs?\b(?=\s*\(\s*non-player character)", re.IGNORECASE), "N P C"),
    (re.compile(r"\bAn(?=\s+NPCs?\b(?!\s*\(\s*non-player character))"), "A"),
    (re.compile(r"\ban(?=\s+NPCs?\b(?!\s*\(\s*non-player character))"), "a"),
    (re.compile(r"\bHUDs?\b(?=\s*\(\s*heads?[- ]up display)", re.IGNORECASE), "H U D"),
    (re.compile(r"\bAn(?=\s+(?:HUD|H\.U\.D\.)s?\b(?!\s*\(\s*heads?[- ]up display))"), "A"),
    (re.compile(r"\ban(?=\s+(?:HUD|H\.U\.D\.)s?\b(?!\s*\(\s*heads?[- ]up display))"), "a"),
    (re.compile(r"\b(?:HUD|H\.U\.D\.)['\u2019]s\b", re.IGNORECASE), "heads-up display's"),
    (re.compile(r"\b(?:HUD|H\.U\.D\.)s['\u2019](?!\w)", re.IGNORECASE), "heads-up displays'"),
    (re.compile(r"\bH\.U\.D\.s\b", re.IGNORECASE), "heads-up displays"),
    (re.compile(r"\bH\.U\.D\.(?=\s|$|[),;:!?\-'\"\u2019])", re.IGNORECASE), "heads-up display"),
    (re.compile(r"\bSTD[ -]?(\d+)\b"), r"S T D \1"),
    (re.compile(r"\bFOSS\b(?=\s*\(\s*Free and Open[- ]Source Software)", re.IGNORECASE), "F O S S"),
    (re.compile(r"\bFSF\s+foundation\b", re.IGNORECASE), "Free Software Foundation"),
    (re.compile(r"\bFSF\b(?=\s*\(\s*Free Software Foundation)", re.IGNORECASE), "F S F"),
    (re.compile(r"\bNICs?\b(?=\s*\(\s*Network Interface Card)"), "N I C"),
    (re.compile(r"\bVMs?\b(?=\s*\(\s*Virtual Machine)", re.IGNORECASE), "V M"),
    (re.compile(r"\bdx/dy\b", re.IGNORECASE), "D X over D Y"),
    (re.compile(r"\bdy/dx\b", re.IGNORECASE), "D Y over D X"),
    (re.compile(r"\bER\s*=\s*EPR\b"), "E R equals E P R"),
    (re.compile(r"(?<![<=-])<=(?!=)\s*(?=\$?\d|[A-Za-z])"), "less than or equal to "),
    (re.compile(r"(?<![>=-])>=(?!=)\s*(?=\$?\d|[A-Za-z])"), "greater than or equal to "),
    # Raspberry Pi / Slice-O'Pi / RasPi / Dual-Pi ("Pie" / "Pies", never "pees" / "piss")
    (re.compile(r"\bRaspberry[- \t]+Pi['\u2019]?s\b", re.IGNORECASE), "Raspberry Pies"),
    (re.compile(r"\bRaspberry[- \t]+Pi\b", re.IGNORECASE), "Raspberry Pie"),
    (re.compile(r"\bSlice-O['\u2019-]?Pi['\u2019]?s\b", re.IGNORECASE), "Slice-Oh-Pies"),
    (re.compile(r"\bSlice-O['\u2019-]?Pi\b", re.IGNORECASE), "Slice-Oh-Pie"),
    (re.compile(r"\bO['\u2019]Pi\b", re.IGNORECASE), "Oh-Pie"),
    (re.compile(r"\bRasPi['\u2019]?s\b", re.IGNORECASE), "Razz Pies"),
    (re.compile(r"\bRasPi\b", re.IGNORECASE), "Razz Pie"),
    (re.compile(r"\b(Dual|Single|Multi|Twin)-Pi['\u2019]?s\b", re.IGNORECASE), r"\1-Pies"),
    (re.compile(r"\b(Dual|Single|Multi|Twin)-Pi\b", re.IGNORECASE), r"\1-Pie"),
    (re.compile(r"\bPi['\u2019]s\b"), "Pies"),
    (re.compile(r"\b(?:Pie|Pi)\s+5['\u2019]?s\b"), "Pie fives"),
    (re.compile(r"\b(?:Pie|Pi)\s+4['\u2019]?s\b"), "Pie fours"),
    # Data transfer rates (58.64 MiB/s, 550 KiB/s, 100 MB/s, 1 GB/s)
    (re.compile(r"(?<![\d.,])\b1\s*[kK][iI]?[bB]\s*/\s*s(?:ec(?:ond)?)?\b"), "1 kilobyte per second"),
    (re.compile(r"\b(\d[\d,]*(?:\.\d+)?)\s*[kK][iI]?[bB]\s*/\s*s(?:ec(?:ond)?)?\b"), r"\1 kilobytes per second"),
    (re.compile(r"(?<![\d.,])\b1\s*[mM][iI]?[bB]\s*/\s*s(?:ec(?:ond)?)?\b"), "1 megabyte per second"),
    (re.compile(r"\b(\d[\d,]*(?:\.\d+)?)\s*[mM][iI]?[bB]\s*/\s*s(?:ec(?:ond)?)?\b"), r"\1 megabytes per second"),
    (re.compile(r"(?<![\d.,])\b1\s*[gG][iI]?[bB]\s*/\s*s(?:ec(?:ond)?)?\b"), "1 gigabyte per second"),
    (re.compile(r"\b(\d[\d,]*(?:\.\d+)?)\s*[gG][iI]?[bB]\s*/\s*s(?:ec(?:ond)?)?\b"), r"\1 gigabytes per second"),
    # Data sizes: singular 1 (1MB, 1 MB, 1KB) vs. plural quantities (500KB, 105 KB, 47.69 MiB, 4GB, 2TB)
    (re.compile(r"(?<![\d.,])\b1\s*[kK][iI]?[bB]\b"), "1 kilobyte"),
    (re.compile(r"\b(\d[\d,]*(?:\.\d+)?)\s*[kK][iI]?[bB]\b"), r"\1 kilobytes"),
    (re.compile(r"(?<![\d.,])\b1\s*[mM][iI]?[bB]\b"), "1 megabyte"),
    (re.compile(r"\b(\d[\d,]*(?:\.\d+)?)\s*[mM][iI]?[bB]\b"), r"\1 megabytes"),
    (re.compile(r"(?<![\d.,])\b1\s*[gG][iI]?[bB]\b"), "1 gigabyte"),
    (re.compile(r"\b(\d[\d,]*(?:\.\d+)?)\s*[gG][iI]?[bB]\b"), r"\1 gigabytes"),
    (re.compile(r"(?<![\d.,])\b1\s*[tT][iI]?[bB]\b"), "1 terabyte"),
    (re.compile(r"\b(\d[\d,]*(?:\.\d+)?)\s*[tT][iI]?[bB]\b"), r"\1 terabytes"),
)

# 2. Case-Insensitive Domains, Brands, & Jargon (auto-sorted longest-first)
CASE_INSENSITIVE_TERMS = (
    # Domains & repo files
    ("mikelev.in", "Mike L E V dot eye N"),
    ("sunpug.io", "Sun Pug dot eye oh"),
    ("qamy.ai", "Q A my dot A I"),
    ("npvg.org", "N P V G dot org"),
    ("levinix.org", "Levinix dot org"),
    ("levinux.com", "Levinux dot com"),
    ("guerillatech.com", "Guerilla Tech dot com"),
    ("pipulate.com", "Pipulate dot com"),
    ("prerender.io", "Pre-render dot eye oh"),
    ("tryprofound.com", "try profound dot com"),
    ("hittail.com", "Hit Tail dot com"),
    ("HitTail", "Hit Tail"),
    ("commodore.net", "Commodore dot net"),
    ("exa.ai", "Exa dot A I"),
    ("llms.txt", "L L M S dot text"),
    ("qamy.ai.zip", "Q A my dot A I dot zip"),
    ("brain.zip", "brain dot zip"),
    ("book.zip", "book dot zip"),
    ("00_START_HERE.md", "zero zero start here dot M D"),
    ("brain_start_here.md", "brain start here dot M D"),
    ("foo_files.py", "foo files dot P Y"),
    ("publishizer.py", "publish-izer dot P Y"),
    ("apply.py", "apply dot P Y"),
    ("terms.py", "terms dot P Y"),
    ("GLOSSARY.md", "GLOSSARY dot M D"),
    ("README.md", "README dot M D"),
    ("AGENTS.md", "AGENTS dot M D"),
    ("SKILL.md", "SKILL dot M D"),
    ("AUDIT.md", "AUDIT dot M D"),
    ("_atproto.mikelev.in", "underscore A T proto dot Mike L E V dot eye N"),
    ("_atproto", "underscore A T proto"),
    ("@mikelev.in", "at Mike L E V dot eye N"),
    ("go.bsky.app", "go dot B sky dot app"),
    ("bsky.social", "B sky dot social"),
    ("bsky.app", "B sky dot app"),
    ("youtube.com", "YouTube dot com"),
    ("youtu.be", "YouTube dot B E"),
    ("prompt_foo.py", "prompt foo dot P Y"),
    ("ytstage.py", "Y T stage dot P Y"),
    ("yt_watch.py", "Y T watch dot P Y"),
    ("weebo.py", "Wee-boh dot P Y"),
    ("db.py", "D B dot P Y"),
    ("pinball_card.py", "pinball card dot P Y"),
    ("googledocizer.py", "google-doc-izer dot P Y"),
    ("norma_extract.py", "norma extract dot P Y"),
    ("dots_extract.py", "dots extract dot P Y"),
    ("optics_deed.py", "optics deed dot P Y"),
    ("optics_deed.zip", "optics deed dot zip"),
    ("flake.nix", "flake dot nix"),
    ("init.lua", "init dot loo-uh"),
    ("prompt.md", "prompt dot M D"),
    ("access.log", "access dot log"),
    ("vodcast.xml", "vod-cast dot X M L"),
    # Industry & stack terms
    ("Feedonomics", "Feed-oh-nomics"),
    ("Clickgeddon", "Click-geddon"),
    ("Botgeddon", "Bot-geddon"),
    ("SaaS", "Software as a Service"),
    ("SerpApi", "surp A P I"),
    ("SERPs", "surps"),
    ("SERP", "surp"),
    ("Sunpugio", "Sun-pug-ee-oh"),
    ("SunPug", "Sun Pug"),
    ("DetSys", "Det Sys"),
    ("Ahrefs", "A H refs"),
    ("Semrush", "S E M rush"),
    ("360i", "three sixty eye"),
    ("SQLite", "S Q Lite"),
    ("FastHTML", "Fast H T M L"),
    ("HTMX", "H T M X"),
    ("HUDs", "heads-up displays"),
    ("HUD", "heads-up display"),
    ("ChatGPT", "Chat G P T"),
    ("Nginx", "Engine X"),
    ("PyPI", "Pie P I"),
    ("kubectl", "kube control"),
    ("stdout", "standard out"),
    ("stderr", "standard error"),
    ("stdin", "standard in"),
    ("stdio", "standard I O"),
    ("rsync", "R sync"),
    ("JSON-LD", "J S O N L D"),
    ("JSONL", "J S O N L"),
    ("d3.min.js", "D 3 dot min dot J S"),
    ("d3.js", "D 3 dot J S"),
    ("d3js", "D 3 J S"),
    # Crawlers
    ("OAI-SearchBot", "O A I SearchBot"),
    ("ExaSearchBot", "Exa Search Bot"),
    ("ExaUser", "Exa User"),
    ("ClaudeBot", "Claude Bot"),
    ("ShapBot", "Shap Bot"),
    ("AhrefsBot", "A H refs Bot"),
    ("SemrushBot", "S E M rush Bot"),
    ("meta-webindexer", "meta web indexer"),
    ("meta-externalagent", "meta external agent"),
    ("facebookexternalhit", "facebook external hit"),
    ("Baiduspider-render", "Bye-doo spider render"),
    ("Baiduspider", "Bye-doo spider"),
    ("Perplexity-User", "Perplexity User"),
    ("ChatGPT-User", "Chat G P T User"),
    ("LinkedInBot", "Linked In Bot"),
    ("LinkupBot", "Link-up Bot"),
    # Storytime & AI-Readiness ore terms
    ("Hilkhot Safrut", "Hil-kote Sah-froot"),
    ("Münchhausen", "Moonk-how-zen"),
    ("Munchhausen", "Moonk-how-zen"),
    ("Inter-webs", "inter webs"),
    ("Interwebs", "inter webs"),
    ("Inter-web", "inter web"),
    ("Interweb", "inter web"),
    ("G.I. Bill", "G I Bill"),
    ("GI Bill", "G I Bill"),
    ("blipverts", "blip-verts"),
    ("blipvert", "blip-vert"),
    ("Bobiverse", "Bob-ih-verse"),
    ("Landauer", "Lan-dower"),
    ("Susskind", "Suss-kinned"),
    ("Feynman", "Fine-man"),
    ("Pareto", "Puh-ray-toe"),
    ("AKA", "A K A"),
    ("scikit-learn", "sci-kit learn"),
    ("scikit_learn", "sci-kit learn"),
    ("sklearn", "S K learn"),
    ("TruncatedSVD", "Truncated S V D"),
    ("Karpathy", "Kar-path-ee"),
    ("Kalman", "Kahl-mahn"),
    ("GNU Guix", "G N U Geeks"),
    ("Guix", "Geeks"),
    ("xfreerdp", "X free R D P"),
    ("freerdp", "free R D P"),
    ("AmigaDOS", "Amiga doss"),
    ("FreeDOS", "Free doss"),
    ("MS-DOS", "M S doss"),
    ("POSIX", "pah-zicks"),
    ("Alacritty", "alacrity"),
    ("Bézier", "bez-ee-ay"),
    ("Bezier", "bez-ee-ay"),
    ("pyfiglet", "pie fig-let"),
    ("FIGlet", "fig-let"),
    ("BitBlt", "bit-blit"),
    ("ambigrams", "am-bih-grams"),
    ("ambigram", "am-bih-gram"),
    ("Reschke", "Resh-kuh"),
    ("Yutes", "yoots"),
    ("Yute", "yoot"),
    ("Mike-E", "Mike E"),
    ("Yen Sid-ton", "Yen Sid ton"),
    ("Numan Imrodad", "Noo-mahn Im-roh-dad"),
    ("Imrodad", "Im-roh-dad"),
    ("Exidor", "Ex-ih-dor"),
    ("Daedalus", "Ded-uh-lus"),
    ("Icarus", "Ik-uh-rus"),
    ("Starlink", "Star-link"),
    ("Grimoires", "grim-wahrs"),
    ("Grimoire", "grim-wahr"),
    ("Vernor Vinge", "Vernor Vin-jee"),
    ("Vinge", "Vin-jee"),
    ("McClane", "Mick-Clane"),
    ("Gruber", "Groo-ber"),
    ("Nakatomi", "Nah-kah-toe-mee"),
    ("CD-ROMs", "C D roms"),
    ("CD-ROM", "C D rom"),
    ("KV-caches", "K V caches"),
    ("KV-cache", "K V cache"),
    ("30-AND-3", "thirty and three"),
    ("DnD", "D and D"),
    ("Weebo", "Wee-boh"),
    ("Gleick", "Glike"),
    ("Wiener", "Wee-ner"),
    ("Previous Léon", "Previous Lay-on"),
    ("Previous Leon", "Previous Lee-on"),
    ("Rhett Caan", "Rhett Kahn"),
    ("Eelco", "Eel-koh"),
    ("Dolstra", "Dole-struh"),
    ("Leibniz", "Libe-nitz"),
    ("Lorentz", "Lor-ents"),
    ("Lorenz", "Lor-enz"),
    ("Sapir-Whorf", "Suh-peer Worf"),
    ("Multics", "Mull-ticks"),
    ("Unics", "Yoo-nicks"),
    ("Tramiel", "Trah-mell"),
    ("Sculley", "Skully"),
    ("Scully", "Skully"),
    ("Shoshin", "show-shin"),
    ("Kaizen", "kai-zen"),
    ("NetOps", "Net Ops"),
    ("SecOps", "Sec Ops"),
    ("FinOps", "Fin Ops"),
    ("DevOps", "Dev Ops"),
    ("GitOps", "Git Ops"),
    ("ATProto", "A T Proto"),
    ("Bluesky", "Blue sky"),
    ("bsky", "B sky"),
    ("ytlinkedin", "Y T Linked In"),
    ("ytbgm", "Y T B G M"),
    ("ytfb", "Y T F B"),
    ("ytx", "Y T X"),
    ("weeboh", "Wee-boh H"),
    ("vodcasts", "vod-casts"),
    ("vodcast", "vod-cast"),
    ("Xvfb", "X V F B"),
    ("xfwm4", "X F W M 4"),
    ("x11grab", "X 11 grab"),
    ("x11vnc", "X 11 V N C"),
    ("h264_nvenc", "H 264 N V enc"),
    ("NVENC", "N V enc"),
    ("ffmpeg-full", "F F mpeg full"),
    ("ffmpeg", "F F mpeg"),
    ("ffprobe", "F F probe"),
    ("PipeWire", "Pipe Wire"),
    ("tmux", "tee-mux"),
    ("stty", "S T T Y"),
    ("MediaSession", "Media Session"),
    ("Grothendieck", "Grow-ten-deek"),
    ("Notaplebius", "Not-uh-pleeb-ee-us"),
    ("Poka-Yoke", "poh-kah yoh-kay"),
    ("Jidoka", "jee-doh-kah"),
    ("Kanban", "kahn-bahn"),
    ("Setun", "Seh-toon"),
    ("bitnet.cpp", "Bit-Net dot C P P"),
    ("BitNet", "Bit-Net"),
    ("ARexx", "Ay-Rex"),
    ("PETSCII", "pet-skee"),
)

# 3. Exact-Case Acronyms & MixedCase Proper Nouns (auto-sorted longest-first)
EXACT_CASE_TERMS = (
    ("NixOS", "Nix O S"),
    ("TripOS", "Trip O S"),
    ("macOS", "Mac O S"),
    ("iOS", "eye O S"),
    ("Pis", "Pies"),
    ("Pi", "Pie"),
    ("OSes", "O S's"),
    ("OS", "O S"),
    ("DOS", "doss"),
    ("WORA", "wore-uh"),
    ("TLDs", "T L Ds"),
    ("TLD", "T L D"),
    ("IaC", "I A C"),
    ("NPvg", "N P V G"),
    ("LPvg", "L P V G"),
    ("ISPs", "I S Ps"),
    ("ISP", "I S P"),
    ("KV", "K V"),
    ("RPGs", "R P Gs"),
    ("RPG", "R P G"),
    ("GPTBot", "G P T Bot"),
    ("OpenGraph", "Open Graph"),
    ("InnerTube", "Inner Tube"),
    ("FCrDNS", "F C R D N S"),
    ("RLVR", "R L V R"),
    ("RLHF", "R L H F"),
    ("vi", "vee eye"),
    ("FOSS", "Free and Open Source Software"),
    ("FSF", "Free Software Foundation"),
    ("NICs", "Network Interface Cards"),
    ("NIC", "Network Interface Card"),
    ("VMs", "Virtual Machines"),
    ("VM", "Virtual Machine"),
    ("KVM", "K V M"),
    ("RFCs", "R F C's"),
    ("RFC", "R F C"),
    ("SEOs", "S E O's"),
    ("SEO", "S E O"),
    ("ARCs", "arks"),
    ("ARC", "ark"),
    ("AEOs", "A E O's"),
    ("AEO", "A E O"),
    ("GEOs", "G E O's"),
    ("GEO", "G E O"),
    ("AIO", "A I O"),
    ("ADNS", "A D N S"),
    ("O2O", "O 2 O"),
    ("Nein", "Nine"),
    ("Juan", "Wahn"),
    ("QED", "Q E D"),
    ("SGE", "S G E"),
    ("RAG", "R A G"),
    ("MCP", "M C P"),
    ("GSC", "G S C"),
    ("GA4", "G A 4"),
    ("PDPs", "P D Ps"),
    ("PDP", "P D P"),
    ("PLPs", "P L Ps"),
    ("PLP", "P L P"),
    ("SKUs", "S K Us"),
    ("SKU", "S K U"),
    ("CTAs", "C T As"),
    ("CTA", "C T A"),
    ("KPIs", "K P Is"),
    ("KPI", "K P I"),
    ("CMOs", "C M Os"),
    ("CMO", "C M O"),
    ("CTOs", "C T Os"),
    ("CTO", "C T O"),
    ("CEOs", "C E Os"),
    ("CEO", "C E O"),
    ("CFOs", "C F Os"),
    ("CFO", "C F O"),
    ("CIOs", "C I Os"),
    ("CIO", "C I O"),
    ("CISOs", "C I S Os"),
    ("CISO", "C I S O"),
    ("CRO", "C R O"),
    ("ROI", "R O I"),
    ("CMS", "C M S"),
    ("SREs", "S R Es"),
    ("SRE", "S R E"),
    ("PII", "P I I"),
    ("GDPR", "G D P R"),
    ("CPRA", "C P R A"),
    ("WAF", "W A F"),
    ("CDNs", "Content Distribution Networks"),
    ("CDN", "Content Distribution Network"),
    ("NPCs", "non-player characters"),
    ("NPC", "non-player character"),
    ("TF-IDF", "T F I D F"),
    ("SVD", "S V D"),
    ("ADWIN", "ad-win"),
    ("HMMs", "Hidden Markov Models"),
    ("HMM", "Hidden Markov Model"),
    ("DOM", "D O M"),
    ("HTTPS", "H T T P S"),
    ("HTTP", "H T T P"),
    ("HTML", "H T M L"),
    ("SSH", "S S H"),
    ("CLI", "C L I"),
    ("TUI", "T U I"),
    ("URL's", "U R ellz"),
    ("URLs", "U R ellz"),
    ("URL", "U R L"),
    ("URIs", "U R Is"),
    ("URI", "U R I"),
    ("APIs", "A P Is"),
    ("API", "A P I"),
    ("DNS", "D N S"),
    ("TLS", "T L S"),
    ("SSL", "S S L"),
    ("W3C", "W 3 C"),
    ("CPUs", "C P Us"),
    ("CPU", "C P U"),
    ("GPUs", "G P Us"),
    ("GPU", "G P U"),
    ("LLMs", "L L Ms"),
    ("LLM", "L L M"),
    ("KiB", "kilobytes"),
    ("MiB", "megabytes"),
    ("GiB", "gigabytes"),
    ("TiB", "terabytes"),
    ("KB", "kilobytes"),
    ("MB", "megabytes"),
    ("GB", "gigabytes"),
    ("TB", "terabytes"),
    ("BAM", "bam"),
    ("PRs", "P Rs"),
    ("PR", "P R"),
    ("TTS", "text to speech"),
    ("OOB", "out of band"),
    ("FYI", "for your information"),
    ("MIT", "M I T"),
    ("IETF", "I E T F"),
    ("IEEE", "I triple E"),
    ("MOS", "M O S"),
    ("SVGs", "S V Gs"),
    ("SVG", "S V G"),
    ("D3", "D 3"),
    ("EPR", "E P R"),
    ("GKAAUAH", "G K A A U A H"),
    ("VODs", "V O Ds"),
    ("VOD", "V O D"),
    ("ASTs", "A S Ts"),
    ("AST", "A S T"),
    ("WIP", "W I P"),
    ("TTYs", "T T Ys"),
    ("TTY", "T T Y"),
    ("PTYs", "P T Ys"),
    ("PTY", "P T Y"),
    ("OBS", "O B S"),
    ("VNC", "V N C"),
    ("RTMP", "R T M P"),
    ("WOPR", "Whopper"),
    ("LUCA", "Loo-kuh"),
    ("RSS", "R S S"),
    ("XML", "X M L"),
    ("MP4", "M P 4"),
    ("MP3", "M P 3"),
)

# Multiline speaker-turn normalizers for Storytime Markdown articles
AI_SPEAKER_LABEL_PAT = (
    r"(?:(?:Gemini|Claude|ChatGPT|OpenAI|Opus|Sonnet|Shipmunk|Chip)\b"
    r"(?:[ \t]+(?:\d+(?:\.\d+)*"
    r"|Argon|Carbon|Neon|Helium|Krypton|Xenon|Radon"
    r"|Pro|Flash|Ultra|Nano|High|Medium|Low"
    r"|Opus|Sonnet|Haiku|Code|User|Web|Bot"
    r"|Thinking|Exp|Experimental|Preview|Lite|Mini|Max|Plus|Turbo"
    r"|o\d+|O'Theseus"
    r"|[A-Za-z][A-Za-z0-9-]{1,15}(?=[ \t]+(?:High|Medium|Low|Pro|Flash|Ultra|Nano|Lite|Mini|Max|Plus|Thinking|Preview|Exp)\b))){0,6}"
    r"|AI)"
)

SPEAKER_TURN_RULES = (
    (
        re.compile(
            r"(?m)^[ \t]*(?:\*\*[ \t]*(?:MikeLev\.in|Mike[ \t]+Levin|Mike[- ]+E|Mike|Me|Human|Operator)[ \t]*:?[ \t]*\*\*[ \t]*:?|(?:MikeLev\.in|Mike[ \t]+Levin|Mike[- ]+E|Mike|Me|Human|Operator)[ \t]*:)[ \t]*(?:\r?\n[ \t]*(?!\*\*[ \t]*(?:Gemini|Claude|ChatGPT|OpenAI|Opus|Sonnet|Shipmunk|AI|MikeLev\.in|Mike|Me|Human|Operator)\b|PP4HEADINGSTART|#{1,6}[ \t]))*",
            re.IGNORECASE,
        ),
        "\n\nMike: ",
    ),
    (
        re.compile(
            rf"(?m)^[ \t]*\*{1,2}[ \t]*({AI_SPEAKER_LABEL_PAT})[ \t]*:?[ \t]*\*{1,2}[ \t]*:?[ \t]*(?:\r?\n[ \t]*(?!\*{1,2}[ \t]*(?:Gemini|Claude|ChatGPT|OpenAI|Opus|Sonnet|Shipmunk|Chip|AI|MikeLev\.in|Mike|Me)\b|PP4HEADINGSTART|#{1,6}[ \t]))*",
            re.IGNORECASE,
        ),
        r"\n\n\1: ",
    ),
)


def _compile_literal_term(term: str, flags: int = 0) -> re.Pattern:
    lead = r"\b" if (term[0].isalnum() or term[0] == "_") else r"(?<!\w)"
    tail = r"\b" if (term[-1].isalnum() or term[-1] == "_") else r"(?!\w)"
    return re.compile(f"{lead}{re.escape(term)}{tail}", flags)


INLINE_TTS_MAP = tuple(
    list(REGEX_TERMS)
    + [
        (_compile_literal_term(term, re.IGNORECASE), repl)
        for term, repl in sorted(CASE_INSENSITIVE_TERMS, key=lambda pair: -len(pair[0]))
    ]
    + [
        (_compile_literal_term(term, 0), repl)
        for term, repl in sorted(EXACT_CASE_TERMS, key=lambda pair: -len(pair[0]))
    ]
)

MARKDOWN_TTS_MAP = SPEAKER_TURN_RULES + INLINE_TTS_MAP

_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\u2060\ufeff]")
_FENCED_BLOCK_RE = re.compile(r"(?ms)^[ \t]*(`{3,}|~{3,})[^\n]*\n.*?^[ \t]*\1[ \t]*$")
_HRULE_RE = re.compile(r"^[ \t]*(?:[-*_][ \t]*){3,}$")
_ORDERED_ITEM_RE = re.compile(r"^[ \t]*(\d{1,2})\.[ \t]+(\S.*)$")
_UNORDERED_ITEM_RE = re.compile(r"^[ \t]*[-*+][ \t]+(\S.*)$")
_BLOCK_BOUNDARY_RE = re.compile(
    r"^[ \t]*(?:\d{1,2}\.[ \t]+|[-*+][ \t]+|PP4HEADINGSTART|#{1,6}[ \t]|(?:[-*_][ \t]*){3,}$|>|\||`{3,}|~{3,})"
)
_TERMINAL_PUNCT_RE = re.compile(r"[.!?:][*_\"')\]]*$")

_SPOKEN_CARDINALS = {
    1: "One",
    2: "Two",
    3: "Three",
    4: "Four",
    5: "Five",
    6: "Six",
    7: "Seven",
    8: "Eight",
    9: "Nine",
    10: "Ten",
    11: "Eleven",
    12: "Twelve",
    13: "Thirteen",
    14: "Fourteen",
    15: "Fifteen",
    16: "Sixteen",
    17: "Seventeen",
    18: "Eighteen",
    19: "Nineteen",
    20: "Twenty",
}


def _expand_numbered_segment(segment: str) -> str:
    """Expand Markdown ordered and bulleted list items with paragraph pauses for TTS."""
    lines = segment.split("\n")
    out_lines: list[str] = []
    prev_allows_list = True
    just_closed_list = False
    idx = 0
    while idx < len(lines):
        line = lines[idx]
        stripped = line.strip()
        is_hrule = bool(_HRULE_RE.match(line))
        ord_match = None if is_hrule else _ORDERED_ITEM_RE.match(line)
        unord_match = None if (is_hrule or ord_match) else _UNORDERED_ITEM_RE.match(line)
        if (ord_match and (prev_allows_list or int(ord_match.group(1)) == 1)) or unord_match:
            if ord_match:
                num = int(ord_match.group(1))
                lead = f"{_SPOKEN_CARDINALS.get(num, str(num))}. "
                first_part = ord_match.group(2).strip()
            else:
                lead = ""
                first_part = unord_match.group(1).strip()
            parts = [first_part]
            idx += 1
            while idx < len(lines) and lines[idx].strip() and not _BLOCK_BOUNDARY_RE.match(lines[idx]):
                parts.append(lines[idx].strip())
                idx += 1
            body = " ".join(parts)
            if body and not _TERMINAL_PUNCT_RE.search(body):
                body += "."
            if out_lines and out_lines[-1] != "":
                out_lines.append("")
            out_lines.append(f"{lead}{body}")
            if idx < len(lines):
                out_lines.append("")
            prev_allows_list = True
            just_closed_list = True
            continue
        if just_closed_list and not stripped:
            just_closed_list = True
            prev_allows_list = True
            idx += 1
            continue
        just_closed_list = False
        out_lines.append(line)
        prev_allows_list = (
            (not stripped)
            or stripped.endswith(":")
            or stripped.startswith("#")
            or stripped.startswith("PP4HEADINGSTART")
        )
        idx += 1
    return "\n".join(out_lines)


def expand_markdown_lists_for_tts(text: str) -> str:
    """Expand Markdown numbered and bulleted lists outside fenced code blocks for Piper TTS cadence."""
    if not text:
        return ""
    cleaned = _ZERO_WIDTH_RE.sub("", str(text))
    chunks: list[str] = []
    last_end = 0
    for match in _FENCED_BLOCK_RE.finditer(cleaned):
        if match.start() > last_end:
            chunks.append(_expand_numbered_segment(cleaned[last_end : match.start()]))
        chunks.append(match.group(0))
        last_end = match.end()
    if last_end < len(cleaned):
        chunks.append(_expand_numbered_segment(cleaned[last_end:]))
    return "".join(chunks)


def apply_inline_tts_terms(text: str) -> str:
    """Apply phonetic ear-orthography rules to a single title, station break, or spoken line."""
    if not text:
        return ""
    out = _ZERO_WIDTH_RE.sub("", str(text))
    for pattern, spoken_repl in INLINE_TTS_MAP:
        out = pattern.sub(spoken_repl, out)
    return re.sub(r"[ \t]+,", ",", out)


def apply_markdown_tts_terms(text: str) -> str:
    """Strip Markdown rules/tables/box-art and apply speaker + phonetic rules for Storytime articles."""
    if not text:
        return ""
    out = expand_markdown_lists_for_tts(text)
    out = re.sub(r"(?m)^[ \t]*(?:[-*_][ \t]*){3,}$", "", out)
    out = re.sub(r"(?m)^[ \t]*\|[ \t:|-]+\|[ \t]*$", "", out)
    out = re.sub(
        r"(?m)^[ \t]*\|(.+)\|[ \t]*$",
        lambda m: ", ".join(c.strip() for c in m.group(1).split("|") if c.strip()),
        out,
    )
    out = re.sub(r"[─━│┃┌┐└┘├┤┬┴┼═║╔╗╚╝╠╣╦╩╬░▒▓█▲▼◄►]{2,}", " ", out)
    out = re.sub(r"\s*(?:<-->|<->|-->|->|==>|<==)\s*", ", ", out)
    for pattern, spoken_repl in MARKDOWN_TTS_MAP:
        out = pattern.sub(spoken_repl, out)
    return re.sub(r"[ \t]+,", ",", out)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        print(apply_inline_tts_terms(" ".join(sys.argv[1:])))
    else:
        demo = "Killing the $10K Pre-Render Scam: SaaS & SERPs for SEOs at SunPug.io with 911 LLM Optics ($10K/mo vs $10K, 1MB vs 500KB)"
        print(f"Loaded {len(INLINE_TTS_MAP)} inline TTS rules.")
        print(f"  IN : {demo}")
        print(f"  OUT: {apply_inline_tts_terms(demo)}")
