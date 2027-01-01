#!/usr/bin/env python3
"""
🌲 forest.py -- The station-break (forest) roll.

The trees roll is the reverse-chronological article reading in show.py. The
forest roll is this slow, front-loaded necklace of self-contained "beads" -- the
station-identification breaks that interleave between articles.

Each bead is an ordered cue-list in the SAME sheet-music grammar perform_show
already speaks: ("SAY", text), ("PATRONUS", key-or-dict), ("WINDOW",
"script.py:seconds[:arg]"), ("VISIT", url), ("WAIT", seconds), ("CLOSE", _).
That is the cathedral-of-one collapse: the forest inherits the full brush set
through the existing dispatcher instead of carrying its own special-cased
unpacking. Editing the forest is now editing data here, not the threading-heavy
engine in stream.py.

ORDER IS PRIORITY: _station_index resets to 0 on every process restart
(episodic by design), so bead 0 is the highest-traffic "opening commercial."
A viewer who tunes in mid-stream must be able to make sense of any single bead
cold -- no bead may depend on having heard its predecessor.

WINDOW grammar note: the optional third field is a single argument forwarded to
the script (e.g. the Figlet card label). It is delimited by ':' so the argument
must not itself contain a colon. Bare labels like "THE ITCH" are fine.
"""

# 5-PART STATION IDENTIFICATION ARCHITECTURE:
# Every bead in STATION_SEGMENTS follows the 5-beat funnel:
#   1. Figlet Card (CARD)
#   2. What's Happening Here + Viral Trigger (SAY while HUD panels are visible)
#   3. What Article Is Being Read & How to Read It in Full ({CURRENT_ARTICLE})
#   4. Consulting Call-to-Action ($10,000/mo HTML pre-render savings via RFC 9110/9111/9421)
#   5. The ASCII Art Developing the Running "Forest Through the Trees" Story (PATRONUS + SAY)

# --- Station-Break Report Timing Constants ---
# REPORT_POST_LINGER_SECONDS: Snappy 2s beat after the "Bam!" punchline before
# run_station_break() closes the Rich chart overlay (~2/3 compressed duration).
# REPORT_WINDOW_CAP_SECONDS: Safety ceiling for the Alacritty overlay window;
# run_station_break() closes the window deterministically once post_linger ends.
REPORT_POST_LINGER_SECONDS = 2
PATRONUS_POST_LINGER_SECONDS = 6
REPORT_WINDOW_CAP_SECONDS = 40
REPORT_WINDOW_COLUMNS = 138
REPORT_WINDOW_LINES = 38
REPORT_H_MARGIN = 3
REPORT_V_MARGIN = 2

# ==============================================================================
# 🌲 FOREST MESSAGING CONTROL DECK (Single Source of Truth — `forest` in Vim)
#   1. HUD Chrome, Curtains & LED Ticker    (consumed by logs.py)
#   2. Show Open, Cast Cues & HUD Tour      (consumed by score.py & stream.py)
#   3. Tittle Bumpers & 911 Optics Slot     (consumed by stream.py)
#   4. Lineage Codas, Story CTA & Sign-Off  (consumed by score.py)
#   5. Breaking Standby & Scheduled Reboot  (consumed by stream.py)
#   6. Station-Break Beads & Attract Copy   (STATION_SEGMENTS below)
# ==============================================================================

# --- 1. HUD Chrome, Stage Curtains & LED Billboard (logs.py) ---
BASE_APP_TITLE = "A.I. FISHTANK STORY-TIME — https://mikelev.in · https://sunpug.io"
HUD_SUBTITLE_LEAD = "RFC 9110 · RFC 9421 · JS Trapdoor"
FOUNDING_COHORT_GOAL = 1000
SUNPUG_BORDER_LEFT_WING = " ☀️ sunpug.io "
SUNPUG_BORDER_CORE = " FOSS AI-READINESS & 911 OPTICS: https://sunpug.io · curl -fsSL sunpug.io | less "
SUNPUG_BORDER_RIGHT_WING = " sunpug.io ☀️ "
JS_PANEL_TITLE = "⚡ DOM HYDRATION TRAPDOOR (Bots Executing JS)"
MD_PANEL_TITLE = "🧠 RFC 9110 MARKDOWN NEGOTIATORS (Accept: text/markdown)"
JS_BUMP_TITLE = "▾ END OF LIST — HANDING OFF TO MARKDOWN HUD ➔"
MD_BUMP_TITLE = "▾ END OF LIST — RELAXING HUD FOR 30S ⏸"
STAGE_LEFT_CURTAIN_LINES = ("", "Mike-E", "the", "Apprentice", "")
STAGE_RIGHT_CURTAIN_LINES = ("", "Shipmunk", "O'", "Theseus!", "")
TICKER_TOP_PRIORITY = "MIKELEV.IN/DISCORD"
DEFAULT_TICKER_MESSAGE = "CURRENTLY PLAYING | MIKELEV.IN/LATEST | TAKE CONTROL! | MIKELEV.IN/DISCORD"

# --- 2. Show Opening, Cast Cues & Around-the-HUDs Tour (score.py / stream.py) ---
SHOW_OPEN_CARD_LABEL = "A.I. FISHTANK\nPINBALL"
SHOW_OPEN_WITH_STORY_TEMPLATE = (
    "Greetings, entity. Welcome to A.I. Fishtank Pinball and Story-Time on Honeybot! "
    "Pull back the plunger with Claude, Chat G P T, Perplexity, or cloaked Grok while we play {role_s} number {jb0}, titled: {title}."
)
SHOW_OPEN_FALLBACK_SAY = (
    "Greetings, entity. Welcome to A.I. Fishtank Pinball and Story-Time on Honeybot! "
    "Bounce Claude, Chat G P T, Perplexity, or cloaked Grok off our live Nix O S web-log bumpers."
)
MIKE_TURN_CUE_TEXT = "Mike E, the Apprentice."
SHIPMUNK_TURN_CUE_TEXT = "Shipmunk O'Theseus!"
OVERTURE_CLOSING_TEMPLATE = "Pull back the plunger — curtain up on Act One of: {title}."
INTERMISSION_CLOSING_TEMPLATE = (
    "That concludes our midpoint intermission for: {title}. "
    "Ready to defeat the Final Boss and snap two Raspberry Pis inline as your own Pinball Machine? Start at Sun Pug dot eye oh, and join us at Mike L E V dot eye N slash discord."
)
HUD_CIRCLE_TOUR_STOPS = (
    ("norma", "Welcome inside A.I. Fishtank Story-Time — and live A.I. Fishtank Pinball! Swimming across the top glass is our unfiltered Engine X webserver: paste any Mike L E V dot eye N link into Claude, Chat G P T, or Perplexity to ring our bumpers-bells here live — the exact edge visibility enterprises unlock with chained D N S, Orange two Orange and other C D N streams like it that give you back the insights of old-fashioned first-person data web log-files -- establishing one hundred percent cause-and-effect the way it used to be. That means you publish something. You see the AI bots ingest it. Then you see the referrals it creates. This is the way it's supposed to be and is far better than the increasingly broken JavaScript beacon third-party dashboards like Google and Adobe Analytics that are less useful every day because most AI bots don't fire those JavaScript beacons.", "narrator", "inactive", "inactive", "logs"),
    ("norma", "In the lower-left heads-up display is the JavaScript D O M Hydration Trapdoor, catching crawlers like G P T Bot, O A I SearchBot, and Meta executing client-side JavaScript.", "narrator", "inactive", "inactive", "js"),
    ("norma", "In the lower-right heads-up display is Who Accepts Markdown, tracking R F C 91 10 Accept text slash markdown negotiations paired with R F C 91 11 Vary Accept edge caching.", "narrator", "inactive", "inactive", "md"),
    ("norma", "Flanking the center billboard are our two Storytime players. I am Norma Centroid, reading stage directions and every section headline. On stage left is Mike E, the Apprentice.", "narrator", "curtain", "curtain", "cast"),
    ("mike", "Measuring wire truth on bare metal, one verified git diff at a time.", "left", "active", "inactive", "cast"),
    ("norma", "And on stage right is Shipmunk O'Theseus, our A I collaborator.", "narrator", "inactive", "curtain", "cast"),
    ("shipmunk", "Context verified! High-bandwidth reasoning through a deterministic airlock!", "right", "inactive", "active", "cast"),
)

# --- 3. Tittle Bumpers, Current-Article Line & 911 Optics Slot (stream.py) ---
TITTLE_BUMPER_LABEL = "SUNPUG.IO &\nMIKELEV.IN"
TITTLE_BUMPER_LINES = (
    "AI-Readiness tools at SunPug.io. Long-form articles and the AI-ready zip-file at MikeLev.in. ",
    "Grab the free tools at SunPug.io. Get the zip-file for AI at MikeLev.in. ",
    "Next generation S E O tools at SunPug.io. Deep-dive essays at MikeLev.in. ",
)
CURRENT_ARTICLE_SPOKEN_TEMPLATE = "The story currently playing in the fishtank is titled: {title}. To read all three depths or listen on your phone with the screen off like a podcast, visit {dest}."
OPTICS_SLOT_CHECK_SAY = "Checking self-hosted, vendor-independent Sun Pug instance for a live 911 L L M Optics spectrometer one-page crawl AI-Readiness demonstration."
OPTICS_SLOT_FALLBACK_SAY = "911 L L M Optics stacks sixteen wire-truth lenses on any U R L — raw H T T P headers, source H T M L versus hydrated D O M, and R F C 9110 Markdown readiness — sealed in a S H A 256 deed."

# --- 4. Lineage Codas, End-of-Story CTA & Full-Loop Sign-Off (score.py) ---
GLOBAL_WEEBO_STEM = "pair-shannon-wiener"
GLOBAL_WEEBO_DURATION = 32.0
GLOBAL_WEEBO_HEADING = "The 1948 Cybernetic Coda"
GLOBAL_WEEBO_SAY = (
    "Gemini: In 1948, James Gleick's odd couple — Claude Shannon juggling on a unicycle at Bell Labs, "
    "and Norbert Wiener pacing in a three-piece suit at MIT — mapped both halves of that puzzle. "
    "Building wartime anti-aircraft predictors, Wiener proved that yanking controls on delayed signals "
    "causes wild overshoot; steady steering requires damped, full-day feedback rather than twitchy triggers. "
    "Meanwhile, Shannon proved digital bits copy forever with zero generation loss. "
    "Terrified by free infinite copies, corporate middlemen dragged computing back to 1965 mainframe "
    "time-sharing and called it the Cloud: scrape the public commons for free, freeze it into locked "
    "weights, and charge rent per click."
)
LINEAGE_WEEBO_CODAS = (
    {"stem": GLOBAL_WEEBO_STEM, "duration": GLOBAL_WEEBO_DURATION, "heading": GLOBAL_WEEBO_HEADING, "say": GLOBAL_WEEBO_SAY},
    {
        "stem": "pair-lovelace-hopper",
        "duration": 30.0,
        "heading": "The Software and Compiler Pioneers",
        "say": (
            "Gemini: Long before cloud dashboards hid the machine, two pioneers turned raw hardware into human language. "
            "In 1843, Ada Lovelace looked past Charles Babbage's brass gears in Note G and saw that stepped punch-card "
            "algorithms could weave symbolic logic, inventing software itself. A century later, Rear Admiral Grace Hopper "
            "pulled an actual moth from the Mark Two relay logbook, handed skeptics eleven-point-eight-inch nanosecond wires, "
            "and built the A-Zero compiler — proving we could program computers in plain words instead of raw octal codes."
        ),
    },
    {
        "stem": "pair-turing-church",
        "duration": 30.0,
        "heading": "The 1936 Computability Twins",
        "say": (
            "Gemini: In 1936, Alan Turing and Alonzo Church solved the bedrock riddle of computation from opposite sides. "
            "At Cambridge, Turing imagined a mechanical head stepping along an explicit paper tape of ones and zeros. "
            "At Princeton, Church built lambda calculus — pure mathematical functions transforming inputs without hidden side effects. "
            "The Church-Turing Thesis proved both paths compute the exact same universe — and this sovereign stack marries both: "
            "Church's pure functional Nix flakes pinning the environment, and Turing's inspectable local state tape recording every step."
        ),
    },
)
END_OF_STORY_CARD_LABEL = "SUNPUG.IO &\nMIKELEV.IN"
END_OF_STORY_CTA_SAY = (
    "Ready to defeat the Final Boss and own your own home-lab A.I. Observatory Fishtank Pinball Machine? "
    "Grab the free local-first tools at SunPug.io, read or listen on demand at MikeLev.in, "
    "and join the Founding 1,000 at MikeLev.in/discord — "
    "a human operator monitors this fishtank and can break in live at any time. "
    "Reach out to him in chat but please permit him at least a minute to reply before you skedaddle. "
)
END_OF_STORY_SEAL_STEM = "seal-ambigram"
END_OF_STORY_WIZARD_STEM = "seal-ambigram-wizard"
END_OF_STORY_CTA_INTRO_SAY = (
    "Ready to defeat the Final Boss and own your own home-lab A.I. Observatory Fishtank Pinball Machine?"
)
END_OF_STORY_CTA_CARD_SAY = (
    "Grab the free local-first tools at SunPug.io, read or listen on demand at MikeLev.in, "
    "and join the Founding 1,000 at MikeLev.in/discord."
)
END_OF_STORY_CTA_BODY_SAY = f"Norma: {END_OF_STORY_CTA_INTRO_SAY} {END_OF_STORY_CTA_CARD_SAY}"
END_OF_STORY_CTA_LEAD_SAY = "Norma: A human operator monitors this fishtank..."
END_OF_STORY_CTA_CUT_SAY = "Norma: and can break in live at any time. Reach out to him in the chat but please allow him at least a minute to reply before you skedaddle."
LOOP_SIGNOFF_STEM = "brand-sunpug-ermine"
LOOP_SIGNOFF_DURATION = 18.0
LOOP_SIGNOFF_HEADING = "Full-Loop Studio Sign-Off"
LOOP_SIGNOFF_SAY = (
    "Norma: That wraps a full two-story broadcast cycle from Sun Pug dot eye oh — more skills, less A.I. — "
    "proudly brought to you by Entertaining Ermine Productions: actually just one guy and a rescued 10 year old "
    "laptop that performs like you see here by dumping Windows Eleven and using the Portable Operating System Interface standards."
)

# --- 5. Breaking-News Standby & Scheduled Refresh (stream.py) ---
STANDBY_INTRO_LINE = "Breaking news! A new story was just published, and this episode of Story-Time is wrapping up so the new episode can begin."
STANDBY_MAINTENANCE_LINE = "Minor maintenance is occurring and this article will continue reading in a moment..."
STANDBY_LOOP_LINES = (
    "To catch the brand-new episode from the top, rejoin right now at YouTube.com/MikeLevin/live — that is YouTube dot com slash M I K E L E V I N slash live. "
    "If you want someone else to hear something genuinely new alongside you, forward that permanent live link right now; if you arrive during the stream rollover, give it a quick refresh and the new broadcast will appear. ",
    "If you are actually here seeing this live performance wrap up at the moment of first broadcast, you are witnessing primary research before it ever enters an A I training run. ",
    "None of this is trained into the parametric memory of today's frontier models, meaning this is genuinely new information per Claude Shannon's landmark paper, A Mathematical Theory of Communication, where anything an A I regurgitates purely from frozen weights is zero-bit noise. ",
    "This live-broadcast and the articles being read here are not that. "
    "The author is macheteing his way through the Noosphere of things being experimentally done for maybe the first time ever. ",
    "This is The Signal. "
    "If this episode earned its keep, drop a five-dollar coin in the tip jar at mikelev.in/tip, validate everything inside your own A I with mikelev.in/brain.zip, grab the free toolkit at SunPug.io, and join the Founding 1,000 at mikelev.in/discord. "
    "See you in moments at YouTube.com/MikeLevin/live — welcome to The Information. ",
)
REBOOT_WARN_TICKER = "SCHEDULED RESET IN 2 MIN | STREAM STAYS CONNECTED | ARCHIVE RESUMES IN 5S"
REBOOT_ANNOUNCEMENT_TEXT = (
    "Scheduled fishtank refresh. "
    "Clearing memory now — stay tuned, the live stream stays connected and Story-Time resumes in just a moment."
)

WHATS_HAPPENING_BEAT = (
    "Welcome to A.I. Fishtank Story-Time — the 24-hour radio drama that doubles as live A.I. Fishtank Pinball on an unmasked HTTP origin wire. "
    "Pull back the plunger and play right now: paste any mikelev.in link into Claude, Chat G P T, or Perplexity "
    "and watch its retrieval agent bounce off our R F C 9110 Markdown bumpers and ring the studio bell on screen — "
    "or fire Grok's cloaked stealth crawler and watch the raw server log catch it anyway. "
    "You don't need a closet server for this visibility at work: chained D N S and Cloudflare Orange two Orange log streams unlock the same wire truth on any enterprise stack. "
    "And if you defeat the Final Boss here, the grand prize is owning your own Pinball Machine — "
    "snapping two Raspberry Pis inline behind your home fiber drop via SunPug.io, and joining the Founding 1,000 at mikelev.in/discord."
)

CURRENT_ARTICLE_BEAT = "{CURRENT_ARTICLE}"

CONSULTING_CTA_BEAT = (
    "Who do you call when legacy search optimization breaks? "
    "HTTP authors Roy Fielding and Mark Nottingham spent years evolving RFC 7231 into RFC 9110 and RFC 9111 — "
    "literally nine-eleven-zero and nine-eleven-one, binary zero and one wired directly into your existing CDN Edge. "
    "Just like Mobile-First Responsive Web Design created a decade of consulting in the 2010s, "
    "serving HTML to browsers and clean RFC 9110 Markdown to AI agents from one URL — cached via RFC 9111 Vary Accept alongside clean sitemap.xml and llms.txt feeds — "
    "buys every enterprise twelve months of cover to retire six-figure SEO crawlers and $10K/mo JavaScript pre-render middleware while rebuilding their origin as a three-hop Markdown feed. "
    "All it takes is 60 seconds using your Macbook or Windows laptop to grab a Sun Pug at SunPug.io, "
    "or connect for enterprise ADNS and edge architecture at mikelev.in/discord."
)

PRIMARY_FEED_CARD = "PRIMARY\nFEED 1-2-3"
PRIMARY_FEED_SAY = (
    "Forty-thousand-foot view: why your public website is your primary A I feed — "
    "and live back-end Agentic Commerce in three steps."
)
PRIMARY_FEED_LINES = [
    "Step one: wind down wasteful weekly industrial S E O crawls and fragile ten-thousand-dollar-a-month off-C D N JavaScript pre-render proxies to fund your entire A I Readiness transition.",
    "Step two: make your free-and-open website your primary feed — clean L L M S dot text and hierarchical sitemap dot X M L files guide any agent in three hops to bimodal R F C 9110 Markdown pages carrying live J SON L D offers, refreshed instantly by batch-purging changed URLs at the C D N edge with zero cron jobs.",
    "Step three: what you are watching on this live server log is genuine back-end Agentic Commerce theater — every human or A I agent hitting MikeLev.in slash tip logs wire truth with addresses masked on screen right up to the final-mile zero-key checkout handoff, or type 9 1 1 in live chat to audit a site on air!",
]

NOTES_FROM_THE_WIRE_CARD = "NOTES FROM\nTHE WIRE"
NOTES_FROM_THE_WIRE_TICKER = "MIKELEV.IN/BRAIN.ZIP"

NOTES_FROM_THE_WIRE_BEAT = (
    "Mike-E: Many of you will find this Socratic Dialogue between me Mike E and my always getting better "
    "Super-intelligent sub-contractor, Shipmunk O'Theseus, difficult to follow — and that is understandable. "
    "This site is ground zero for the transformation of the field of S E O into A I Readiness. "
    "There will always be a man in the middle now in search, that man being a machine, "
    "and the primary goal is getting into the parametric memory of all future A I models so they just know your brand without even needing an expensive tool call — "
    "but when they do, nothing is more than three-hop Markdown, leveraging the C D N Edge until you fix your site at Origin. "
    "What to do is grab the C D rom that comes with this book, Future-proofing Yourself in the Age of AI, at MikeLev.in slash brain dot zip — "
    "a portable zip archive you download and drop into your favorite Web ChatBot A I, "
    "be it Claude, Chat G P T, Perplexity, Google Gemini, or Grok — it doesn't matter. "
    "All will be made clear to you whichever one you choose. "
    "In the mysterious caverns below the Cloud castle, your odyssey continues against the awesome forces "
    "and Infanto-Rays that oppose your digital sovereignty — so be valiant, space warrior! "
    "Lead on, adventurer. Your quest awaits!"
)
NOTES_FROM_THE_WIRE_RELAY_CARD = "NOTES FROM\nTHE WIRE"
NOTES_FROM_THE_WIRE_RELAY_TICKER = "MIKELEV.IN/BRAIN.ZIP | YOUTUBE.COM/MIKELEVIN"
NOTES_FROM_THE_WIRE_RELAY_BEAT = (
    "Mike-E: Quick booth note for our long-stay listener. "
    "When our simple theater counter holds steady across a full half-hour cycle without climbing — "
    "or when brain dot zip has just flown off the shelf — we retire the repeat download commercial. "
    "Usually that means one of three things: "
    "either you are genuinely hooked on this local-first A I rabbit hole, "
    "you forgot this browser tab was open behind another window, "
    "or your cat has claimed the Dripulate soundtrack and Shipmunk's voice as hypnotic Cat T V. "
    "If this is background code-music or Cat T V, carry right on — we are glad for the company. "
    "And if an idea here actually earned its keep, YouTube's feed never promotes a forty-minute Linux terminal fishtank on its own — "
    "so discovery runs on human-to-human relay. "
    "Skip the generic social blast, and think of the one friend you trust for a sharp second opinion. "
    "Send them MikeLev.in slash brain dot zip with a simple dare: "
    "drop this zip into Claude, Chat G P T, Gemini, or Grok, read the opening rhyme it hits on byte one, "
    "and ask what this thing is and whether it holds water. "
    "One curious friend poking the same cartridge is how a real chain reaction starts."
)


def _make_station_bead(card_label, card_say, capstone_cue, forest_story_lines, post_linger=None, ticker=""):
    """Assemble a brisk station showcase bead: Title Card -> Report/Art Overlay -> Top-Level Findings."""
    card_d = {"label": card_label, "say": card_say, **({"ticker": ticker} if ticker else {})}
    cues = [("CARD", card_d), capstone_cue, ("WAIT", 1)]
    is_win = isinstance(capstone_cue, tuple) and capstone_cue[:1] == ("WINDOW",)
    is_art = isinstance(capstone_cue, tuple) and capstone_cue[:1] in (("PATRONUS",), ("MEDIA",))
    for line in forest_story_lines:
        cues.append(("SAY", line))
    if post_linger is None:
        post_linger = REPORT_POST_LINGER_SECONDS if is_win else (PATRONUS_POST_LINGER_SECONDS if is_art else 0)
    if post_linger > 0:
        cues.append(("WAIT", int(post_linger)))
    return cues


GOOGLE_PINCER_BEAD = _make_station_bead(
    "THE GOOGLE\nPINCER",
    "You are watching the live pulse of a one-person closet e-commerce server — the same fundamentals as a Shopify store, owned end-to-end by one D I Y builder exposing thirty-two months of Google Search Console receipts.",
    ("MEDIA", {"path": "art-google-pincer", "duration": 50.0, "overlay": True}),
    [
        "Top chart: after a site reset, organic search climbed to four-point-five thousand clicks. Now look at the Coyote because on April twenty-seventh, after 250 articles, a cliff cut ninety percent overnight — even while our S Q Lite logs prove verified Googlebot received thirty-three thousand seven hundred clean two-hundred O K pages and zero four-oh-three blocks.",
        "Bottom chart: eighteen months later after the cold winter, impressions surged past two thousand a day at an improved rank of sixteen-point-five, yet clicks stayed starved at zero-point-five percent while paying Kagi engineers clicked more than twice as much across just four posts. This is a documented recovery from that sudden drop in Google traffic site owners using generative AI content are experiencing all over the world today. A partial recovery took eighteen months. Did you screen shot that? ",
    ],
    post_linger=2,
    ticker="SUNPUG.IO | MIKELEV.IN/TIP",
)

# --- ACTIVE LINEAR-ARC STATION SEGMENTS ---
# Paired with score.py's OVERTURE (Beat 1) and MIDPOINT INTERMISSION (Beat 4):
#   Beat 1 (0%)   : OVERTURE — Around-the-HUDs stage & cast introduction
#   Beat 2 (+7m)  : Bead 0 — RFC 9110 MARKDOWN (:overview data proof + 911 LLM Optics teaser)
#   Beat 3 (+14m) : Bead 1 — 911 LLM OPTICS (FOSS "Screaming Frog for the Age of AI" live showcase @ SunPug.io)
#   Beat 4 (+21m) : Bead 2 — THE GOOGLE PINCER (32-mo Search Console diptych + 1-person DIY closet e-commerce pulse)
#   Beat 5 (50%)  : MIDPOINT INTERMISSION — Around-the-HUDs stage & cast refresh
#   Beat 6a (+7m) : Bead 3 — DOM TRAPDOOR JS EXECS (:bimodal JS hydration proof)
#   Beat 6b (+14m): Bead 4 — PRIMARY FEED 1-2-3 (white_rabbit -> RFC 9110/9111 Edge readiness @ SunPug.io)
STATION_SEGMENTS = [
    _make_station_bead(
        "RFC 9110\nMARKDOWN",
        "Live wire report: who actually asks for R F C 9110 Markdown?",
        ("WINDOW", f"forest.py:{REPORT_WINDOW_CAP_SECONDS}:overview"),
        [
            "{LIVE_REPORT:overview} That busts the doorway-page myth: one canonical U R L serves H T M L and R F C 9110 Markdown from the C D N edge — Bam! Did you screenshot that?",
        ],
        ticker="SUNPUG.IO | RFC9110.ORG",
    ),
    [
        (
            "CARD",
            {
                "label": "911 LLM\nOPTICS",
                "say": "Live fishtank showcase: 911 L L M Optics — the free, one-two-three A I Readiness audit at Sun Pug dot eye oh that replaces the five-hundred-page S E O crawl.",
                "ticker": "SUNPUG.IO | QAMY.AI",
            },
        ),
        ("OPTICS_SLOT", {"handshake_wait": 12.0, "claim_grace": 40.0, "timeout": 180.0}),
    ],
    GOOGLE_PINCER_BEAD,
    _make_station_bead(
        "DOM TRAPDOOR\nJS EXECS",
        "Live wire report: do A I bots execute JavaScript?",
        ("WINDOW", f"forest.py:{REPORT_WINDOW_CAP_SECONDS}:bimodal"),
        [
            "{LIVE_REPORT:bimodal} This contradicts the common wisdom that A I bots don't execute JavaScript. Open A I's and Facebook Meta's do — Bam! Did you screenshot that?",
        ],
        ticker="SUNPUG.IO | RFC9111.IO",
    ),
    _make_station_bead(
        PRIMARY_FEED_CARD,
        PRIMARY_FEED_SAY,
        ("PATRONUS", {"key": "white_rabbit", "duration": 36.0}),
        PRIMARY_FEED_LINES,
        ticker="SUNPUG.IO | MIKELEV.IN/TIP",
    ),
]

YOUTUBE_LIVE_BUMPER_LABEL = "YouTube.com /\nMikeLevin / live"
YOUTUBE_LIVE_ATTRACT_LINE = (
    "Play AI Fishtank Pinball live on YouTube as you future-proof yourself in the Age of AI! "
    "Grab the free book which is really just a zip-file, and drop it into your favorite AI and talk with it about what's going on here. "
    "To play Pinball, bounce Claude, Chat G P T, Perplexity, or cloaked Grok off our streaming Nginx web-log bumpers here. "
    "All this activity is going on with your servers too. You probably don't know it, but it's your right to see the pulse of your site "
    "especially now as all these new agents, commerce and otherwise, are coming to visit. Watch them on your site like we do here. "
    "Don't stay blind. Develop mechanical sympathy like a race-car driver feeling the road. "
    "Think of this as seeing the woman in red in the Matrix-rain of your site. "
    "That is actually a real thing and not just for home-hosted servers like this "
    "but for your Shopify, Salesforce Commerce Cloud and cloud-hosted enterprise servers too. "
    "Everything you see here can be done on your own site through Cloudflare's Orange two Orange chained-DNS "
    "and things exactly like it from Akamai, Fastly and the other content distribution networks also known as C D N's. "
    "This is what is replacing search engine optimization in the world today. You know that feeling you have about Screaming Frog? "
    "This is that, except explicitly for AI-Readiness, hand-holding you through your first AI-Readiness audit from the desktop of any Mac or Windows laptop. "
    "Your site is your primary commerce feed. "
    "This is all based on the ratified standards of the Net by HTTP authors Roy Fielding, Mark Nottingham, Julian Reschke in use at your CDN today. "
    "Few people know -- and fewer still are adapting from the diminished field of SEO "
    "to the lucrative new field of AI-Readiness replacing both Technical SEO and Link Building. "
    "-- at the CDN edge which you can read about in the free book found at Mike Lev dot I N slash brain dot zip. "
)
PODCAST_BRIDGE_LABEL = "MIKELEV.IN\nPODCAST"
PODCAST_BRIDGE_LINE = (
    "Listening in the background? Every story on this station plays on demand at MikeLev.in — "
    "with a two-minute Executive Brief, the three-voice Socratic play, and the unabridged log. "
    "Lock your phone screen and arrow through episodes just like a podcast, "
    "or grab MikeLev.in slash brain dot zip to drop the whole book into your own A I."
)

def format_arcade_leader_callout(lb_path: str = "/tmp/honeybot_leaderboard.json", today_s: str = "") -> str:
    """Return spoken daily #1 arcade leader callout from /tmp/honeybot_leaderboard.json, or open-cabinet invite."""
    import datetime as _dt
    import json as _json
    import re as _re_lb
    from pathlib import Path as _Path
    day = today_s or _dt.datetime.now().strftime("%Y-%m-%d")
    try:
        p = _Path(lb_path)
        data = _json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    except Exception:
        data = {}
    ldr = (data.get("leader") or (data.get("daily_top") or [None])[0]) if (isinstance(data, dict) and data.get("day") == day) else None
    if isinstance(ldr, dict) and int(ldr.get("pts") or 0) > 0:
        tag = _re_lb.sub(r"[^A-Z0-9]", "", str(ldr.get("tag") or "PLY").upper())[:3] or "PLY"
        return f"Today's number one arcade leader is {' '.join(tag)} with {int(ldr['pts']):,} points."
    return "The high-score-board is ready for you to drop your initials — type tag as in graffiti tagging, that's the letters T ehy G followed by your initials to show them in the big ticker you're probably looking at right now."

def build_attract_bumper_speech(lb_path: str = "/tmp/honeybot_leaderboard.json", today_s: str = "") -> str:
    """Combine YOUTUBE_LIVE_ATTRACT_LINE with live daily #1 arcade leader callout."""
    return f"{YOUTUBE_LIVE_ATTRACT_LINE} {format_arcade_leader_callout(lb_path=lb_path, today_s=today_s)}".strip()

import re as _re_tk

_SPOKEN_TICKER_URL_RE = _re_tk.compile(
    r"\b(?:"
    r"(?P<brain>(?:mike\s*l\s*e\s*v\s*(?:\.|dot)\s*(?:in|eye\s*n)|mikelev\.in)\s*(?:/|slash)\s*brain\s*(?:\.|dot)\s*zip)"
    r"|(?P<discord>(?:mike\s*l\s*e\s*v\s*(?:\.|dot)\s*(?:in|eye\s*n)|mikelev\.in)\s*(?:/|slash)\s*discord)"
    r"|(?P<tip>(?:mike\s*l\s*e\s*v\s*(?:\.|dot)\s*(?:in|eye\s*n)|mikelev\.in)\s*(?:/|slash)\s*tip)"
    r"|(?P<live>(?:mike\s*l\s*e\s*v\s*(?:\.|dot)\s*(?:in|eye\s*n)|mikelev\.in)\s*(?:/|slash)\s*live|youtube\s*(?:\.|dot)\s*com\s*(?:/|slash)\s*(?:mikelevin|m\s*i\s*k\s*e\s*l\s*e\s*v\s*i\s*n)\s*(?:/|slash)\s*live)"
    r"|(?P<story>(?:mike\s*l\s*e\s*v\s*(?:\.|dot)\s*(?:in|eye\s*n)|mikelev\.in)\s*(?:/|slash)\s*(?P<sid>\d+|latest))"
    r"|(?P<mikelev>mike\s*l\s*e\s*v\s*(?:\.|dot)\s*(?:in|eye\s*n)|mikelev\.in)"
    r"|(?P<sunpug>sun\s*pug\s*(?:\.|dot)\s*(?:io|eye\s*oh)|sunpug\.io)"
    r"|(?P<qamy>q\s*a\s*my\s*(?:\.|dot)\s*a\s*i|qamy\.ai)"
    r"|(?P<npvg>n\s*p\s*v\s*g\s*(?:\.|dot)\s*org|npvg\.org)"
    r"|(?P<lpvg>l\s*p\s*v\s*g\s*(?:\.|dot)\s*org|lpvg\.org)"
    r"|(?P<levinix>levinix\s*(?:\.|dot)\s*org|levinix\.org)"
    r"|(?P<guerilla>guerilla\s*tech\s*(?:\.|dot)\s*com|guerillatech\.com)"
    r"|(?P<rfc9110>r\s*f\s*c\s*91\s*10\s*(?:\.|dot)\s*org|rfc9110\.org)"
    r"|(?P<rfc9111>r\s*f\s*c\s*91\s*11\s*(?:\.|dot)\s*(?:io|eye\s*oh)|rfc9111\.io)"
    r")\b",
    _re_tk.IGNORECASE,
)
_SPOKEN_TICKER_MAP = {
    "brain": "MIKELEV.IN/BRAIN.ZIP", "discord": "MIKELEV.IN/DISCORD", "tip": "MIKELEV.IN/TIP", "live": "MIKELEV.IN/LIVE",
    "mikelev": "MIKELEV.IN", "sunpug": "SUNPUG.IO", "qamy": "QAMY.AI", "npvg": "NPVG.ORG",
    "lpvg": "LPVG.ORG", "levinix": "LEVINIX.ORG", "guerilla": "GUERILLATECH.COM",
    "rfc9110": "RFC9110.ORG", "rfc9111": "RFC9111.IO",
}

def extract_spoken_urls_for_ticker(text: str) -> str:
    """Extract canonical uppercase LED Ticker URL cards from spoken or literal station-ID copy."""
    urls = []
    for m in _SPOKEN_TICKER_URL_RE.finditer(str(text or "")):
        grp = m.lastgroup or ""
        card = f"MIKELEV.IN/{m.group('sid').upper()}" if grp == "story" else _SPOKEN_TICKER_MAP.get(grp, "")
        if card and card not in urls:
            urls.append(card)
    return " | ".join(urls)

def resolve_bead_ticker(bead) -> str:
    """Combine explicit CARD 'ticker' metadata and spoken URLs across a station-break bead."""
    urls = []
    for cmd, val in (bead or ()):
        if cmd == "CARD" and isinstance(val, dict):
            for part in (p.strip().upper() for p in str(val.get("ticker") or "").split("|") if p.strip()):
                if part not in urls:
                    urls.append(part)
            txt = f"{val.get('label') or ''}\n{val.get('say') or ''}"
        elif cmd == "SAY":
            txt = str(val or "")
        else:
            continue
        for part in (p.strip() for p in extract_spoken_urls_for_ticker(txt).split("|") if p.strip()):
            if part not in urls:
                urls.append(part)
    return " | ".join(urls)

# --- MODULAR STORYTELLING VAULT (INACTIVE IN AUTONOMOUS ROTATION, ON-DEMAND VIA `--bead <key>`) ---
# Preserved intact so no Patronus or Rich telemetry piece is ever buried in git history.
# Summon any archived bead live with: `ytapp tiktok`, `ytapp pachinko`, `ytapp pirates`, etc.
ARCHIVED_STATION_BEADS = {
    "live": [
        (
            "CARD",
            {
                "label": YOUTUBE_LIVE_BUMPER_LABEL,
                "pace": "fast",
                "say": YOUTUBE_LIVE_ATTRACT_LINE,
                "duration": 35.0,
                "linger": 0.6,
            },
        ),
    ],
    "podcast": [
        ("CARD", {"label": PODCAST_BRIDGE_LABEL, "pace": "fast", "say": PODCAST_BRIDGE_LINE, "duration": 35.0, "linger": 0.6}),
    ],
    "notes": [
        ("CARD", {"label": NOTES_FROM_THE_WIRE_CARD, "say": "Notes from the wire.", "duration": 8.0, "linger": 0.2, "ticker": NOTES_FROM_THE_WIRE_TICKER}),
        ("SAY", NOTES_FROM_THE_WIRE_BEAT),
    ],
    "notes_relay": [
        ("CARD", {"label": NOTES_FROM_THE_WIRE_RELAY_CARD, "say": "Notes from the wire.", "duration": 8.0, "linger": 0.2, "ticker": NOTES_FROM_THE_WIRE_RELAY_TICKER}),
        ("SAY", NOTES_FROM_THE_WIRE_RELAY_BEAT),
    ],
    "primary_feed": _make_station_bead(
        PRIMARY_FEED_CARD,
        PRIMARY_FEED_SAY,
        ("PATRONUS", {"key": "white_rabbit", "duration": 36.0}),
        PRIMARY_FEED_LINES,
        ticker="SUNPUG.IO | MIKELEV.IN/TIP",
    ),
    "observatory": _make_station_bead(
        "FISHTANK\nDECODER",
        "New here? How one closet Nix O S laptop runs both this nine-domain web observatory and our twenty-four-seven broadcast studio.",
        ("WINDOW", f"forest.py:{REPORT_WINDOW_CAP_SECONDS}:funnel"),
        [
            "What you are watching is a single Linux machine serving H T M L to browsers and R F C 9110 Markdown to A I crawlers, while streaming its own zero-cookie S Q Lite wire logs live to YouTube.",
            "Every story is compiled with a six-second Markov and wire-telemetry compass sealed inside a verifiable S H A 256 zip archive — proving verified Googlebot received over thirty-three thousand clean two-hundred O K pages with zero four-oh-three blocks while rival A I engines feast on open Markdown.",
        ],
        ticker="QAMY.AI | SUNPUG.IO",
    ),
    "pincer": GOOGLE_PINCER_BEAD,
    "menu": _make_station_bead(
        "STORY\nMENU",
        "Here is the live A.I. Fishtank Story-Time menu.",
        ("WINDOW", f"forest.py:{REPORT_WINDOW_CAP_SECONDS}:menu"),
        [
            "{LIVE_REPORT:menu}",
        ],
    ),
    "white_rabbit": _make_station_bead(
        "911-ZERO &\n911-ONE",
        "Follow the White Rabbit from R F C 7231 straight to R F C 9110 and R F C 9111.",
        ("PATRONUS", {"key": "white_rabbit", "duration": 30.0}),
        ["Bimodal content negotiation and Vary Accept edge caching let one U R L serve visual H T M L to browsers and clean Markdown to A I agents."],
    ),
    "odd_couple": _make_station_bead(
        "SHANNON &\nWIENER 1948",
        "Meet the two 1948 patron saints of cybernetic steering and lossless digital bits.",
        ("MEDIA", {"path": "pair-shannon-wiener", "duration": 28.0, "overlay": True}),
        [
            "In 1948, James Gleick's odd couple — Claude Shannon juggling on a unicycle at Bell Labs, and Norbert Wiener pacing in a three-piece suit at MIT — mapped both halves of this machine.",
            "Wiener proved steady steering requires damped, full-day feedback rather than twitchy overshoot, while Shannon proved digital bits copy forever with zero generation loss — exposing Cloud subscriptions as 1965 mainframe rent.",
        ],
    ),
    "ai_pachinko": _make_station_bead(
        "AI PACHINKO",
        (
            "Every token an A I model generates is a ball dropped through a pachinko parlor of frozen mathematical weights."
        ),
        ("PATRONUS", {"key": "ai_pachinko", "duration": 65.0}),
        [
            "An L L M has no persistent memory of its own between sessions. When the context window closes, its working memory dissolves.",
            "That is why we pair the pachinko machine with a cybernetic governor: plain-text files in git, before-and-after falsifying probes, and wire-truth receipts.",
        ],
    ),
    "mechanical_man": _make_station_bead(
        "THE AIRLOCK",
        (
            "How do you collaborate with frontier A I models without letting hallucinations wreck your production systems? Meet Smith and Tinker's Patent Mechanical Man."
        ),
        ("PATRONUS", {"key": "mechanical_man", "duration": 65.0}),
        [
            "In L. Frank Baum's Oz books, Tik-Tok is a clockwork robot with three separate wind-up keys: one for thought, one for speech, and one for action.",
            "In our workflow, the context compiler winds the thought key, and the model's reply winds the speech key. But the action key stays in the human engineer's hand.",
            "Every code edit passes through an exact-match search and replace airlock with syntax tree verification before touching disk.",
        ],
    ),
    "rfc9421": _make_station_bead(
        "RFC 9421\nWEB BOT AUTH",
        (
            "How do you tell a cryptographically signed A I agent from an unmasked IP cloaker?"
        ),
        ("WINDOW", f"forest.py:{REPORT_WINDOW_CAP_SECONDS}:rfc9421"),
        [
            "This report shows our three-shape bot identity taxonomy in action.",
            "Blue diamonds mark operators sending R F C 9421 Signature-Agent headers on the wire, including Exa Search Bot, Exa User, Ahrefs Bot, and Desearch Bot.",
            "Red stop signs unmask scrapers claiming to be Googlebot from non-Google I P addresses that fail forward-confirmed reverse D N S.",
        ],
    ),
    "doors": _make_station_bead(
        "EIGHT DOORS\nONE ENGINE",
        (
            "Why does one home-hosted Nix O S head-end broadcast across eight distinct domain names? "
            "Because saying more requires saying less to each audience."
        ),
        ("WINDOW", f"forest.py:{REPORT_WINDOW_CAP_SECONDS}:doors"),
        [
            "Each door on this frequency dial scratches one specific engineering itch using the same underlying Software Von Neumann Probe.",
            "Sun Pug dot eye oh frees your A I discussions from disposable browser tabs into portable plain text. "
            "Q A my dot A I seals cryptographic flight-recorder deeds. "
            "N P V G dot org teaches timeless Nix, Python, Vim, and Git skills, while Levinix dot org replaces bloated Electron containers.",
            "Guerilla Tech dot com pits declarative Nix O S against Docker for home hosting, "
            "R F C 9110 dot org demonstrates native Markdown content negotiation, "
            "and R F C 9111 dot eye oh retires wasteful headless pre-render clusters. "
            "Inspect any door safely in your terminal with curl pipe less.",
        ],
    ),
    "schism": _make_station_bead(
        "AI CRAWLER\nSCHISM",
        (
            "Common S E O wisdom claims Open A I crawlers cannot execute JavaScript. "
            "Our bare-metal wire telemetry proves that myth is dead wrong."
        ),
        ("WINDOW", f"forest.py:{REPORT_WINDOW_CAP_SECONDS}:schism"),
        [
            "This report divides the seven major crawler camps by what they actually execute and negotiate on the wire.",
            "Camp one is Open A I, acting like a mini Google: O A I SearchBot and G P T Bot have fired our eight hundred millisecond JavaScript trapdoor over four thousand times while reading zero Markdown files.",
            "Camp two is the Markdown Vanguard, led by Exa dot A I, Parallel dot A I's ShapBot, and Anthropic's Claude User, bypassing the headless browser tax via R F C 9110 Markdown negotiation and R F C 9421 cryptographic signatures.",
            "Camp three is the bulk HTML hose-pullers, Meta and Amazonbot, while the bottom rows show our SQLite primary-key tripwire catching brand-new crawler species the second they debut on the wire.",
        ],
    ),
    "rickroll": _make_station_bead(
        "418 TEAPOT\nRICKROLLED!",
        "Bonus alert! Script-kiddie Rickroll jackpot on our R F C 91 10 status 4 18 teapot trap!",
        ("PATRONUS", {"key": "rickroll_teapot", "duration": 35.0}),
        [
            "Whenever automated zombie scanners rattle WordPress P H P or dot E N V doors on this declarative Nix O S static server, Engine X answers in O of 1 with R F C 91 10 status 4 18, I'm a teapot — poisoning their scraper logs with an ASCII Rickroll and this live YouTube link.",
            "On air, a Schmitt-trigger leaky bucket and B. F. Skinner variable-ratio schedule — starting at 1 in 12 odds and escalating to 1 in 3 or 1 in 1 under heavy fire — turns botnet noise into a surprise jackpot spectacle.",
        ],
    ),
    "pirates": _make_station_bead(
        "CT LOG\nPIRATES",
        (
            "The moment you mint a fresh Let's Encrypt T L S certificate, automated script-kiddie scanners watching the public Certificate Transparency logs pounce on the new domain within seconds."
        ),
        ("WINDOW", f"forest.py:{REPORT_WINDOW_CAP_SECONDS}:pirates"),
        [
            "Look at the crimson horizontal bars on this Intrusion Detection report.",
            "Every time we bring a new domain door online, like L P V G dot org or Sun Pug dot eye oh, bots tailing the A C M E certificate stream immediately probe for WordPress logins, dot E N V secrets, and P H P shells hoping to catch an unconfigured server before default passwords are changed.",
            "Because this is a declarative Nix O S appliance serving static representations and an S Q Lite telemetry ledger, there is no P H P runtime or admin login to breach -- every exploit probe shows the attacker's network on the live broadcast and records their exact fingerprint for instant Engine X filtering.",
        ],
    ),
    "funnel": _make_station_bead(
        "KAIZEN\nVELOCITY",
        "Live directional velocity report: fourteen-day Ordinary Least Squares slopes and self-erasing twenty-four-hour unique I P counts across archives, Sun Pug airlocks, and R F C 9110 Markdown.",
        ("WINDOW", f"forest.py:{REPORT_WINDOW_CAP_SECONDS}:funnel"),
        [
            "Cumulative counters flatter the ego because they only ever go up. Fourteen-day sparklines and linear regression slopes show real daily momentum while a twenty-four-hour gate purges raw I P addresses at midnight.",
        ],
    ),
}

DOOR_DIAL_ROWS = (
    ("pipulate", "com", "~/pipulate", "Local-First AI & SEO Readiness Hub"),
    ("npvg", "org", "~/npvg", "Nix, Python, vim & git Future-Proofing"),
    ("qamy", "ai", "~/qamyai", "Flight Data Recorder & QA Archive Deeds"),
    ("levinix", "org", "~/levinix", "Write-Once-Run-Anywhere Nix Flakes"),
    ("sunpug", "io", "~/sunpug", "Portable Plain-Text AI Discussions"),
    ("guerillatech", "com", "~/guerillatech", "NixOS vs. Docker DIY Home-Hosting"),
    ("rfc9110", "org", "~/rfc9110", "HTTP Section 12 Markdown Negotiation"),
    ("rfc9111", "io", "~/rfc9111", "Bimodal Edge Caching (Vary: Accept)"),
)


def _mask_ip(ip_str):
    """Show only the network half of an IP on air; the full address stays in the DB."""
    s = str(ip_str or "")
    if s.lower().startswith("::ffff:"):
        s = s[7:]
    if "." in s:
        return ".".join(s.split(".")[:2]) + ".*.*"
    return ":".join(s.split(":")[:2]) + ":*:*"

def _bar(pct, width=32, fill_color="cyan"):
    """Build a Rich-styled horizontal bar gauge string."""
    p = max(0.0, min(100.0, float(pct)))
    filled = int(round((p / 100.0) * width))
    if p > 0 and filled == 0:
        filled = 1
    empty = max(0, width - filled)
    return f"[{fill_color}]{'█' * filled}[/{fill_color}][dim]{'░' * empty}[/dim]"


import re as _re

_COMPAT_BOT_RE = _re.compile(r"compatible;\s*([A-Za-z0-9._-]+)", _re.IGNORECASE)
_KEYWORD_BOT_RE = _re.compile(
    r"\b([A-Za-z0-9._-]*(?:headlesschrome|bot|spider|crawler|agent|radar|worker|mcp|research|scraper|fetcher|inspector|archiver|httpx|requests|axios|curl|wget|aiohttp|urllib|go-http-client|python)[A-Za-z0-9._-]*)",
    _re.IGNORECASE,
)
_LEADING_AGENT_RE = _re.compile(r"^([A-Za-z0-9._-]+?)(?:/[\d.]+|\s+\(|\s*$)")
_ROLLUP_PREFIX_RE = _re.compile(r"^\[(\+\d+)\]\s*")
_VERIFIED_TOKENS = {"ExaSearchBot", "AhrefsBot", "DesearchBot", "ShapBot"}


def _detect_bot_token(ua_str, known_bots=()):
    """Extract the self-identifying bot/agent token from a User-Agent string (matching logs.py)."""
    s = (ua_str or "").strip()
    if not s or s == "-":
        return None
    for bot_name in sorted(known_bots, key=len, reverse=True):
        if bot_name in s:
            m_ext = _re.search(rf"({_re.escape(bot_name)}[A-Za-z0-9._-]*)", s)
            return m_ext.group(1).strip(";/() ") if m_ext else bot_name
    for m in _COMPAT_BOT_RE.finditer(s):
        tok = m.group(1).strip(";/() ")
        if tok and tok.upper() not in ("MSIE", "MOZILLA"):
            return tok
    if not s.startswith(("Mozilla/", "AppleWebKit/", "(")):
        m_lead = _LEADING_AGENT_RE.match(s)
        if m_lead:
            return m_lead.group(1).strip()
    m_kw = _KEYWORD_BOT_RE.search(s)
    if m_kw:
        tok = m_kw.group(1).strip(";/() ")
        if tok.lower() not in ("mozilla", "applewebkit", "safari", "chrome", "gecko", "khtml", "mobile"):
            return tok
    return None


def _format_bot_identity_and_sig(ua_str, known_bots=(), max_sig_len=58):
    """Return (badge, identity_text, sig_text) matching the lower HUD tables in logs.py."""
    from rich.text import Text
    raw = (ua_str or "").strip()
    is_spoof = raw.startswith("[SPOOFED-IP] ")
    if is_spoof:
        raw = raw[len("[SPOOFED-IP] "):].strip()
    is_verified = raw.startswith("[VERIFIED] ")
    if is_verified:
        raw = raw[len("[VERIFIED] "):].strip()
    rollup_badge = ""
    m_rollup = _ROLLUP_PREFIX_RE.match(raw)
    if m_rollup:
        rollup_badge = m_rollup.group(1)
        raw = raw[m_rollup.end():].strip()
    bot_token = _detect_bot_token(raw, known_bots=known_bots)
    if not is_spoof and not is_verified and bot_token in _VERIFIED_TOKENS:
        is_verified = True
    short_bot = (bot_token or "Browser/Other")[:18]
    if is_spoof:
        badge = "🛑"
        identity_str = f"🛑 {short_bot[:11]} (Cloak)"
        id_style = "bold red"
        sig_style = "red"
    elif is_verified:
        badge = "🔷"
        identity_str = f"🔷 {short_bot}"
        id_style = "bold deep_sky_blue1"
        sig_style = "deep_sky_blue1"
    else:
        badge = "🟠"
        identity_str = f"🟠 {short_bot}"
        id_style = "bold orange1"
        sig_style = "dim green"
    clean_ua = raw.replace("Mozilla/5.0 ", "")
    clean_ua = _re.sub(r"AppleWebKit/[\d.]+\s*\(KHTML,\s*like\s*Gecko\)\s*;?\s*", "... ", clean_ua)
    budget = max(20, max_sig_len - (len(rollup_badge) + 1 if rollup_badge else 0))
    if len(clean_ua) > budget:
        clean_ua = clean_ua[: budget - 1] + "…"
    body_text = Text(clean_ua, style=sig_style)
    if bot_token and bot_token in clean_ua:
        body_text.highlight_regex(_re.escape(bot_token), id_style)
    if rollup_badge:
        sig_text = Text.assemble((f"{rollup_badge} ", "bold bright_yellow"), body_text)
    else:
        sig_text = body_text
    return badge, Text(identity_str, style=id_style), sig_text


_SPOKEN_BOT_NAMES = {
    "meta-externalagent": "Meta's External Agent",
    "meta-webindexer": "Meta Web Indexer",
    "oai-searchbot": "Open A I's SearchBot",
    "gptbot": "Open A I's G P T Bot",
    "chatgpt-user": "Chat G P T User",
    "exasearchbot": "Exa Search Bot",
    "exauser": "Exa User",
    "shapbot": "Parallel dot A I's ShapBot",
    "claudebot": "Anthropic's ClaudeBot",
    "claude-user": "Anthropic's Claude User",
    "claude-code": "Anthropic's Claude Code",
    "keenablebot": "Keenable Bot",
    "googlebot": "unmasked Googlebot I P cloakers",
    "headlesschrome": "Headless Chrome",
    "bytespider": "Bytespider",
    "amazonbot": "Amazonbot",
}


def _spoken_bot_label(raw_ua: str, known_bots=()) -> str:
    """Convert a raw or rolled-up User-Agent row into a clean TTS-friendly bot name."""
    s = str(raw_ua or "").strip()
    if "Stealth Cloud Renderers" in s:
        return "unbadged Google Cloud Chrome and Edge renderers"
    is_spoof = s.startswith("[SPOOFED-IP] ")
    for pfx in ("[SPOOFED-IP] ", "[VERIFIED] "):
        if s.startswith(pfx):
            s = s[len(pfx):].strip()
    s = _ROLLUP_PREFIX_RE.sub("", s).strip()
    tok = _detect_bot_token(s, known_bots=known_bots) or "Browser Agent"
    low = tok.lower()
    if is_spoof and "googlebot" in low:
        return "unmasked Googlebot I P cloakers"
    if low in _SPOKEN_BOT_NAMES:
        return _SPOKEN_BOT_NAMES[low]
    return tok.replace("-", " ").replace("_", " ")


import threading as _threading

_REPORT_META_TTL_SEC = 240.0
_REPORT_RENDER_LOCK = _threading.Lock()


def _query_bimodal_totals(cur) -> tuple:
    """Compute (eligible_html, js_telem_hits, cloud_triggers, cloud_ips, claude_triggers, claude_ips) without nested-loop LIKE scans."""
    cur.execute(
        """
        SELECT COALESCE(SUM(t.count), 0)
        FROM telemetry t
        JOIN ips i ON t.ip_id = i.id
        JOIN paths p ON t.path_id = p.id
        WHERE t.served_md = 0
          AND +i.value NOT LIKE '127.%'
          AND +i.value NOT LIKE '10.%'
          AND +i.value NOT LIKE '192.168.%'
          AND +p.value NOT LIKE '%js_confirm.gif%'
          AND +p.value NOT LIKE '/assets/%'
          AND +p.value NOT LIKE '%.md%'
          AND +p.value NOT LIKE '%.xml%'
          AND +p.value NOT LIKE '%.txt%'
          AND +p.value NOT LIKE '%.json%'
          AND +p.value NOT LIKE '%.css%'
          AND +p.value NOT LIKE '%.js%'
          AND +p.value NOT LIKE '%.ico%'
          AND +p.value NOT LIKE '%.png%'
          AND +p.value NOT LIKE '%.jpg%'
          AND +p.value NOT LIKE '%.jpeg%'
          AND +p.value NOT LIKE '%.gif%'
          AND +p.value NOT LIKE '%.svg%'
          AND +p.value NOT LIKE '%.webp%'
          AND +p.value NOT LIKE '%.woff%'
          AND +p.value NOT LIKE '%.ttf%'
          AND +p.value NOT LIKE '%.zip%'
          AND +p.value NOT LIKE '%.sh%'
        """
    )
    eligible_html = int((cur.fetchone() or [0])[0] or 0)
    cur.execute("SELECT id FROM paths WHERE value LIKE '%js_confirm.gif%'")
    js_pids = [int(r[0]) for r in cur.fetchall() if r and r[0] is not None]
    if not js_pids:
        return eligible_html, 0, 0, 0, 0, 0
    if len(js_pids) <= 500:
        pid_clause = f"t.path_id IN ({','.join(str(pid) for pid in js_pids)})"
        cte_prefix = ""
        join_js = ""
    else:
        cte_prefix = "WITH js_p AS MATERIALIZED (SELECT id FROM paths WHERE value LIKE '%js_confirm.gif%') "
        join_js = "JOIN js_p ON t.path_id = js_p.id "
        pid_clause = "1=1"
    cur.execute(
        f"""
        {cte_prefix}SELECT
            COALESCE(SUM(CASE WHEN +i.value NOT LIKE '127.%' AND +i.value NOT LIKE '10.%' AND +i.value NOT LIKE '192.168.%' THEN t.count ELSE 0 END), 0),
            COALESCE(SUM(CASE WHEN (+i.value LIKE '34.%' OR +i.value LIKE '35.%' OR +i.value LIKE '136.65.%') AND +ua.value LIKE 'Mozilla%' AND +ua.value NOT LIKE '%compatible%' THEN t.count ELSE 0 END), 0),
            COUNT(DISTINCT CASE WHEN (+i.value LIKE '34.%' OR +i.value LIKE '35.%' OR +i.value LIKE '136.65.%') AND +ua.value LIKE 'Mozilla%' AND +ua.value NOT LIKE '%compatible%' THEN i.id END),
            COALESCE(SUM(CASE WHEN +ua.value LIKE '%ClaudeBot%' AND +i.value NOT LIKE '127.%' AND +i.value NOT LIKE '10.%' AND +i.value NOT LIKE '192.168.%' THEN t.count ELSE 0 END), 0),
            COUNT(DISTINCT CASE WHEN +ua.value LIKE '%ClaudeBot%' AND +i.value NOT LIKE '127.%' AND +i.value NOT LIKE '10.%' AND +i.value NOT LIKE '192.168.%' THEN i.id END)
        FROM telemetry t
        {join_js}JOIN ips i ON t.ip_id = i.id
        JOIN user_agents ua ON t.ua_id = ua.id
        WHERE {pid_clause}
        """
    )
    row = cur.fetchone() or (0, 0, 0, 0, 0)
    return (
        eligible_html,
        int(row[0] or 0),
        int(row[1] or 0),
        int(row[2] or 0),
        int(row[3] or 0),
        int(row[4] or 0),
    )


def _approx_count_words(n: int) -> str:
    """Round counts UP with 'about' so spoken narration stays natural and resilient to live-stream ticks."""
    import math
    val = max(0, int(n or 0))
    if val == 0:
        return "0"
    if val < 20:
        return f"about {val}"
    if val < 100:
        return f"about {int(math.ceil(val / 5.0) * 5)}"
    if val < 1_000:
        return f"about {int(math.ceil(val / 10.0) * 10):,}"
    if val < 10_000:
        return f"about {int(math.ceil(val / 100.0) * 100):,}"
    if val < 1_000_000:
        return f"about {int(math.ceil(val / 1000.0) * 1000):,}"
    return f"about {math.ceil((val / 1_000_000.0) * 10.0) / 10.0:.1f} million"


def _approx_pct_words(pct: float, whole_above: float = 10.0) -> str:
    """Round percentages UP behind 'about' so the last decimal never fights the visual chart."""
    import math
    p = max(0.0, float(pct or 0.0))
    if p == 0.0:
        return "0 percent"
    if p >= whole_above:
        return f"about {int(math.ceil(p))} percent"
    return f"about {math.ceil(p * 10.0) / 10.0:.1f} percent"


def _write_report_speech_snapshot(mode: str, payload: dict) -> None:
    import json
    import os
    import time
    from pathlib import Path
    safe = "".join(c for c in str(mode or "overview") if c.isalnum() or c in ("_", "-")) or "overview"
    p = Path(f"/tmp/honeybot_report_{safe}.meta.json")
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    data = dict(payload or {})
    data["updated_at"] = round(time.time(), 3)
    try:
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, p)
    except Exception:
        pass


def _read_report_speech_snapshot(mode: str, max_age: float = _REPORT_META_TTL_SEC):
    import json
    import time
    from pathlib import Path
    safe = "".join(c for c in str(mode or "overview") if c.isalnum() or c in ("_", "-")) or "overview"
    p = Path(f"/tmp/honeybot_report_{safe}.meta.json")
    try:
        if not p.is_file():
            return None
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return None
        if (time.time() - float(data.get("updated_at") or 0.0)) > max_age:
            return None
        return data
    except Exception:
        return None


def _format_overview_speech(total_hits: int, md_reads: int, total_cneg: int, md_pct: float, top_bots: list) -> str:
    names = [bname for bname, _, _ in top_bots[:2] if bname]
    lead = f", led by {' and '.join(names)}" if names else ""
    return f"The gist: {_approx_count_words(md_reads)} native Markdown deliveries — {_approx_pct_words(md_pct)} of all traffic{lead}."


def _format_bimodal_speech(eligible_html: int, js_horizon_hits: int, js_pct: float, top_bots: list) -> str:
    return f"The gist: {_approx_count_words(js_horizon_hits)} live D O M hydrations — {_approx_pct_words(js_pct)} of eligible H T M L."


def _format_menu_speech(total_count: int, entries: list) -> str:
    picks = [
        f"story {e['jukebox_index']}, {e.get('spoken_title') or e.get('raw_title') or ''}".strip()
        for e in (entries or [])[:3]
        if e.get("jukebox_index")
    ]
    if total_count > 0 and picks:
        word = "story" if total_count == 1 else "stories"
        return f"There are {total_count} Puppet Theater {word} ready on demand. Recent picks include {'; '.join(picks)}."
    return "Puppet Theater stories are ready on demand — check the bottom bar for playable story numbers."


def resolve_dynamic_report_speech(text: str) -> str:
    """Replace {LIVE_REPORT:overview}, {LIVE_REPORT:bimodal}, or {LIVE_REPORT:menu} using chart snapshots."""
    s = str(text or "")
    if "{LIVE_REPORT:" not in s:
        return s
    if "{LIVE_REPORT:menu}" in s:
        snap_m = _read_report_speech_snapshot("menu")
        if snap_m and snap_m.get("entries") is not None:
            live_m = _format_menu_speech(int(snap_m.get("total_count") or 0), snap_m.get("entries") or [])
        else:
            try:
                import sys as _m_sys
                from pathlib import Path as _MPath
                _m_dir = str(_MPath(__file__).resolve().parent)
                if _m_dir not in _m_sys.path:
                    _m_sys.path.insert(0, _m_dir)
                import content_loader as _cl
                live_m = _format_menu_speech(len(_cl.get_jukebox_playable_ids()), _cl.get_jukebox_menu_entries(limit=3))
            except Exception:
                live_m = _format_menu_speech(0, [])
        s = s.replace("{LIVE_REPORT:menu}", live_m)
    if "{LIVE_REPORT:" not in s:
        return s
    if "{LIVE_REPORT:overview}" in s:
        snap_ov = _read_report_speech_snapshot("overview")
        if snap_ov and snap_ov.get("top_bots"):
            s = s.replace(
                "{LIVE_REPORT:overview}",
                _format_overview_speech(
                    int(snap_ov["total_hits"]),
                    int(snap_ov["md_reads"]),
                    int(snap_ov["total_cneg"]),
                    float(snap_ov["md_pct"]),
                    snap_ov["top_bots"],
                ),
            )
    if "{LIVE_REPORT:bimodal}" in s:
        snap_bi = _read_report_speech_snapshot("bimodal")
        if snap_bi and snap_bi.get("top_bots"):
            s = s.replace(
                "{LIVE_REPORT:bimodal}",
                _format_bimodal_speech(
                    int(snap_bi["eligible_html"]),
                    int(snap_bi["js_horizon_hits"]),
                    float(snap_bi["js_pct"]),
                    snap_bi["top_bots"],
                ),
            )
    if "{LIVE_REPORT:" not in s:
        return s
    import os
    from pathlib import Path
    os.environ.setdefault("HONEYBOT_DB_READONLY", "1")
    try:
        from db import db, KNOWN_BOTS
        if not Path(db.db_path).exists():
            db.db_path = ":memory:"
            db.init_db()
        conn = db.get_conn()
        try:
            conn.commit()
        except Exception:
            pass
        cur = conn.cursor()
    except Exception:
        cur = None
        KNOWN_BOTS = ()

    if "{LIVE_REPORT:overview}" in s:
        try:
            cur.execute(
                """
                SELECT COALESCE(SUM(t.count), 0)
                FROM telemetry t
                JOIN ips i ON t.ip_id = i.id
                WHERE i.value NOT LIKE '127.%'
                  AND i.value NOT LIKE '10.%'
                  AND i.value NOT LIKE '192.168.%'
                """
            )
            total_hits = int((cur.fetchone() or [0])[0] or 0)
            cur.execute(
                """
                SELECT COALESCE(SUM(t.count), 0)
                FROM telemetry t
                JOIN ips i ON t.ip_id = i.id
                WHERE t.served_md = 1
                  AND i.value NOT LIKE '127.%'
                  AND i.value NOT LIKE '10.%'
                  AND i.value NOT LIKE '192.168.%'
                """
            )
            md_reads = int((cur.fetchone() or [0])[0] or 0)
            snap_ov = _read_report_speech_snapshot("overview")
            if snap_ov and snap_ov.get("top_bots"):
                live_ov = _format_overview_speech(
                    int(snap_ov["total_hits"]),
                    int(snap_ov["md_reads"]),
                    int(snap_ov["total_cneg"]),
                    float(snap_ov["md_pct"]),
                    snap_ov["top_bots"],
                )
            else:
                cneg_rows = db.get_content_neg_agents(limit=30)
                total_cneg = max(1, sum(int(c) for _, c in cneg_rows))
                if total_hits > 0 and cneg_rows:
                    md_pct = round((md_reads / max(1, total_hits)) * 100.0, 2)
                    top_bots = [
                        (_spoken_bot_label(ua, known_bots=KNOWN_BOTS), int(cnt), round((int(cnt) / total_cneg) * 100.0, 1))
                        for ua, cnt in cneg_rows[:4]
                    ]
                    live_ov = _format_overview_speech(total_hits, md_reads, total_cneg, md_pct, top_bots)
                else:
                    raise ValueError("empty overview db")
        except Exception:
            s = live_ov = "The live count is unavailable right now."
        s = s.replace("{LIVE_REPORT:overview}", live_ov)

    if "{LIVE_REPORT:bimodal}" in s:
        try:
            snap_bi = _read_report_speech_snapshot("bimodal")
            if snap_bi and snap_bi.get("top_bots"):
                live_bi = _format_bimodal_speech(
                    int(snap_bi["eligible_html"]),
                    int(snap_bi["js_horizon_hits"]),
                    float(snap_bi["js_pct"]),
                    snap_bi["top_bots"],
                )
            else:
                (
                    eligible_html,
                    js_telem_hits,
                    cloud_triggers,
                    cloud_ips,
                    c_triggers,
                    c_ips,
                ) = _query_bimodal_totals(cur)
                js_rows = list(db.get_js_executors(limit=25))
                if cloud_triggers > 0:
                    js_rows.append((
                        f"[+{max(0, cloud_ips - 1)}] Mozilla/5.0 Chrome/135.0.0.0 Edg/135.0.0.0 (Stealth Cloud Renderers)",
                        cloud_triggers,
                    ))
                if c_triggers > 0 and not any("ClaudeBot" in str(u) for u, _ in js_rows):
                    js_rows.append((f"[+{max(0, c_ips - 1)}] ClaudeBot/1.0", c_triggers))
                js_rows.sort(key=lambda item: int(item[1]), reverse=True)
                total_js_execs = max(1, sum(int(c) for _, c in js_rows))
                js_horizon_hits = js_telem_hits if js_telem_hits > 0 else total_js_execs
                if eligible_html > 0 and js_rows:
                    js_pct = round((js_horizon_hits / max(1, eligible_html)) * 100.0, 2)
                    top_bots = [
                        (_spoken_bot_label(ua, known_bots=KNOWN_BOTS), int(cnt), round((int(cnt) / total_js_execs) * 100.0, 1))
                        for ua, cnt in js_rows[:4]
                    ]
                    live_bi = _format_bimodal_speech(eligible_html, js_horizon_hits, js_pct, top_bots)
                else:
                    raise ValueError("empty bimodal db")
        except Exception:
            s = live_bi = "The live count is unavailable right now."
        s = s.replace("{LIVE_REPORT:bimodal}", live_bi)

    return s


def _build_station_report_panel(mode="overview", panel_width=None):
    """Query honeybot.db in read-only fast mode and return a Rich Panel renderable."""
    import os
    os.environ.setdefault("HONEYBOT_DB_READONLY", "1")
    from rich.panel import Panel
    from rich.table import Table
    from rich.text import Text
    from db import db, KNOWN_BOTS

    from pathlib import Path
    if mode not in ("doors", "menu"):
        if not Path(db.db_path).exists():
            db.db_path = ":memory:"
            db.init_db()
        conn = db.get_conn()
        try:
            conn.commit()
        except Exception:
            pass
        cur = conn.cursor()
    else:
        conn = cur = None

    cneg_rows = []
    spoof_md = 0
    total_cneg = 1
    spoof_pct = 0.0
    auth_pct = 100.0
    if mode in ("overview", "markdown", "bimodal", "rfc9421"):
        cneg_limit = 7 if mode == "bimodal" else 30
        cneg_rows = db.get_content_neg_agents(limit=cneg_limit)
        spoof_md = sum(int(c) for u, c in cneg_rows if str(u).startswith("[SPOOFED-IP]"))
        total_cneg = max(1, sum(int(c) for _, c in cneg_rows))
        spoof_pct = round((spoof_md / total_cneg) * 100.0, 1)
        auth_pct = round(100.0 - spoof_pct, 1)

    tbl = Table(expand=True, show_header=True, header_style="bold cyan", border_style="bright_blue")
    if mode in ("bimodal", "trapdoor"):
        (
            raw_elig_html,
            js_telem_hits,
            cloud_triggers,
            cloud_ips,
            claude_triggers,
            claude_ips,
        ) = _query_bimodal_totals(cur)
        eligible_html_hits = max(1, int(raw_elig_html or 1))
        js_rows = list(db.get_js_executors(limit=25))
        if cloud_triggers > 0:
            js_rows.append((
                f"[+{max(0, cloud_ips - 1)}] Mozilla/5.0 Chrome/135.0.0.0 Edg/135.0.0.0 (Stealth Cloud Renderers: 34.*/35.* GCP & 136.65.*)",
                cloud_triggers,
            ))
        if claude_triggers > 0 and not any("ClaudeBot" in str(u) for u, _ in js_rows):
            js_rows.append((
                f"[+{max(0, claude_ips - 1)}] Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/131.0.0.0 Safari/537.36; ClaudeBot/1.0 (+claudebot@anthropic.com)",
                claude_triggers,
            ))
        js_rows.sort(key=lambda item: int(item[1]), reverse=True)
        total_js_execs = max(1, sum(int(c) for _, c in js_rows))
        js_horizon_hits = js_telem_hits if js_telem_hits > 0 else total_js_execs
        js_pct = round((js_horizon_hits / max(1, eligible_html_hits)) * 100.0, 2)
        js_horizon_5pct = min(100.0, round((js_pct / 5.0) * 100.0, 1))
        _write_report_speech_snapshot(
            mode,
            {
                "eligible_html": eligible_html_hits,
                "js_horizon_hits": js_horizon_hits,
                "total_js_execs": total_js_execs,
                "js_pct": js_pct,
                "top_bots": [
                    (_spoken_bot_label(ua, known_bots=KNOWN_BOTS), int(cnt), round((int(cnt) / total_js_execs) * 100.0, 1))
                    for ua, cnt in js_rows[:4]
                ],
            },
        )

        title_str = "⚡ JS DOM HYDRATION TRAPDOOR (0% → 5.0% OF ELIGIBLE HTML)"
        tbl.add_column("Execs", justify="right", style="bold yellow", width=8, no_wrap=True)
        tbl.add_column("Horizon / Bot Identity", style="bold white", width=25, no_wrap=True)
        tbl.add_column("Denominator Key / Grouped Executor Signature", ratio=4, no_wrap=True)
        tbl.add_column("Horizontal Bar & Share", width=38, no_wrap=True)
        tbl.add_row(
            f"{js_horizon_hits:,}",
            Text("🎯 0% → 5.0% HTML HORIZON", style="bold bright_yellow"),
            Text(
                f"Share of {eligible_html_hits:,} HTML responses that could hydrate DOM (fired 800ms js_confirm.gif)",
                style="bold white",
            ),
            f"{_bar(js_horizon_5pct, 22, 'yellow')} [bold bright_yellow]{js_pct}% / 5.0%[/bold bright_yellow]",
        )
        tbl.add_section()
        max_js = max([int(c) for _, c in js_rows[:10]] or [1])
        for ua, cnt in js_rows[:10]:
            if "Stealth Cloud Renderers" in str(ua):
                badge = "🟠"
                ident_txt = Text("🟠 Cloud Chrome/Edge", style="bold orange1")
                sig_txt = Text.assemble(
                    (f"+{max(0, cloud_ips - 1)} IPs ", "bold bright_yellow"),
                    ("Unbadged GCP 34.*/35.* & 136.65.* headless Chrome/Edge fleet", "dim green"),
                )
            else:
                badge, ident_txt, sig_txt = _format_bot_identity_and_sig(ua, known_bots=KNOWN_BOTS, max_sig_len=50)
            sensor_ident = Text.assemble(("⚡ ", "bold yellow"), ident_txt)
            color = "red" if badge == "🛑" else ("deep_sky_blue1" if badge == "🔷" else "yellow")
            share_of_js = round((int(cnt) / max(1, total_js_execs)) * 100.0, 1)
            tbl.add_row(
                f"{int(cnt):,}",
                sensor_ident,
                sig_txt,
                f"{_bar((int(cnt) / max_js) * 100.0, 22, color)} [{color}]{share_of_js:>4.1f}% of JS[/{color}]",
            )
    elif mode == "rfc9421":
        title_str = "🔷 RFC 9421 WEB BOT AUTH SIGNERS & 🛑 UNMASKED IP CLOAKERS"
        tbl.add_column("Events", justify="right", style="bold deep_sky_blue1", width=7, no_wrap=True)
        tbl.add_column("Bot Identity", style="bold white", width=22, no_wrap=True)
        tbl.add_column("Signature-Agent / Raw Signature", ratio=4, no_wrap=True)
        tbl.add_column("Verification Telemetry", width=34, no_wrap=True)
        cur.execute(
            """
            SELECT s.value, ua.value, SUM(r.count) as total
            FROM rfc9421_logs r
            JOIN sig_agents s ON r.sig_id = s.id
            JOIN user_agents ua ON r.ua_id = ua.id
            GROUP BY s.id, ua.id
            ORDER BY total DESC
            LIMIT 8
            """
        )
        sig_rows = cur.fetchall()
        max_sig = max([int(r[2]) for r in sig_rows] or [1])
        for sig_val, ua_val, cnt in sig_rows:
            _, ident_txt, sig_txt = _format_bot_identity_and_sig(f"[VERIFIED] {ua_val}", known_bots=KNOWN_BOTS, max_sig_len=36)
            combined_sig = Text.assemble((f"{sig_val} ", "bold deep_sky_blue1"), sig_txt)
            tbl.add_row(f"{cnt:,}", ident_txt, combined_sig, _bar((cnt / max_sig) * 100.0, 26, "deep_sky_blue1"))
        tbl.add_section()
        tbl.add_row(
            f"{spoof_md:,}",
            Text("🛑 Googlebot (Cloak)", style="bold red"),
            Text("Unmasked scrapers failing Google IP / FCrDNS verification", style="red"),
            f"{_bar(spoof_pct, 26, 'red')} [bold red]{spoof_pct}%[/bold red]",
        )
        tbl.add_row(
            f"{total_cneg - spoof_md:,}",
            Text("🟠 Authentic Bot UAs", style="bold orange1"),
            Text("Self-asserted RFC 9110 Markdown negotiators", style="dim green"),
            f"{_bar(auth_pct, 26, 'dark_orange')} [bold orange1]{auth_pct}%[/bold orange1]",
        )
    elif mode == "schism":
        title_str = "⚔️ THE 3-CAMP AI CRAWLER SCHISM (BUDGET MYTH-BUSTER) & 🆕 SPECIES RADAR"
        tbl.add_column("Hits", justify="right", style="bold white", width=9, no_wrap=True)
        tbl.add_column("AI Crawler Camp / Debut", style="bold bright_white", width=26, no_wrap=True)
        tbl.add_column("⚡ JS Execs", justify="right", style="bold yellow", width=14, no_wrap=True)
        tbl.add_column("🧠 MD Reads", justify="right", style="bold cyan", width=12, no_wrap=True)
        tbl.add_column("🔷 RFC 9421", justify="right", style="bold deep_sky_blue1", width=12, no_wrap=True)
        tbl.add_column("Wire Verdict & Budget Strategy", ratio=4, no_wrap=True)
        cur.execute(
            """
            WITH camp_map AS (
                SELECT id AS ua_id,
                    CASE
                        WHEN value LIKE '%GPTBot%' OR value LIKE '%OAI-SearchBot%' OR value LIKE '%ChatGPT-User%' THEN '1_openai'
                        WHEN value LIKE '%ExaSearchBot%' OR value LIKE '%ExaUser%' THEN '2_exa'
                        WHEN value LIKE '%ShapBot%' THEN '3_parallel'
                        WHEN value LIKE '%Claude%' OR value LIKE '%anthropic%' THEN '4_anthropic'
                        WHEN value LIKE '%meta-externalagent%' OR value LIKE '%meta-webindexer%' OR value LIKE '%facebookexternalhit%' THEN '5_meta'
                        WHEN value LIKE '%Amazonbot%' THEN '6_amazon'
                        WHEN value LIKE '%Googlebot%' THEN '7_google'
                    END AS camp
                FROM user_agents
            ),
            dl AS (
                SELECT c.camp, SUM(l.count) AS total_hits
                FROM daily_logs l
                JOIN camp_map c ON l.ua_id = c.ua_id
                WHERE c.camp IS NOT NULL
                GROUP BY c.camp
            ),
            js AS (
                SELECT c.camp, SUM(l.count) AS js_triggers
                FROM paths p
                JOIN daily_logs l ON l.path_id = p.id
                JOIN camp_map c ON l.ua_id = c.ua_id
                WHERE c.camp IS NOT NULL AND p.value LIKE '%js_confirm.gif%'
                GROUP BY c.camp
            ),
            md AS (
                SELECT c.camp, SUM(t.count) AS md_reads
                FROM telemetry t
                JOIN camp_map c ON t.ua_id = c.ua_id
                WHERE c.camp IS NOT NULL AND t.served_md = 1
                GROUP BY c.camp
            ),
            sig AS (
                SELECT c.camp, SUM(r.count) AS signed_hits
                FROM rfc9421_logs r
                JOIN camp_map c ON r.ua_id = c.ua_id
                WHERE c.camp IS NOT NULL
                GROUP BY c.camp
            )
            SELECT dl.camp,
                   dl.total_hits,
                   COALESCE(js.js_triggers, 0),
                   COALESCE(md.md_reads, 0),
                   COALESCE(sig.signed_hits, 0)
            FROM dl
            LEFT JOIN js ON js.camp = dl.camp
            LEFT JOIN md ON md.camp = dl.camp
            LEFT JOIN sig ON sig.camp = dl.camp
            ORDER BY dl.camp
            """
        )
        camp_meta = {
            "1_openai": ("⚡ OpenAI (GPT/OAI-Search)", "bold yellow", "Mini-Google: Hydrates JS (OAI=215%); 0 MD"),
            "2_exa": ("🔷 Exa.ai (ExaSearch/User)", "bold deep_sky_blue1", "$2.2B AI Search: 94.5% Native MD + Signed"),
            "3_parallel": ("🔷 Parallel.ai (ShapBot)", "bold deep_sky_blue1", "Agentic Web API: 67.9% Native MD + Signed"),
            "4_anthropic": ("🧠 Anthropic (Claude/User)", "bold cyan", "ClaudeBot scrapes HTML; Claude-User pulls MD"),
            "5_meta": ("⚡ Meta (externalagent)", "bold orange1", "Bulk Hose-Puller: 1.5% JS sample; testing 9421"),
            "6_amazon": ("🟠 Amazon (Amazonbot)", "bold orange1", "Pure Static HTML Scraper: 0 JS, 0 MD"),
            "7_google": ("🛑 Googlebot (All Claims)", "bold red", "Spoof Alert: 99% of 'Googlebot' MD is Fake IP!"),
        }
        for camp_key, tot, js_cnt, md_cnt, sig_cnt in cur.fetchall():
            label, c_style, verdict = camp_meta.get(camp_key, (camp_key, "white", ""))
            tot_i = max(1, int(tot or 0))
            js_pct = round((int(js_cnt or 0) / tot_i) * 100.0, 1)
            tbl.add_row(
                f"{int(tot or 0):,}",
                Text(label, style=c_style),
                f"{int(js_cnt or 0):,} ({js_pct}%)",
                f"{int(md_cnt or 0):,}",
                f"{int(sig_cnt or 0):,}",
                Text(verdict, style=c_style),
            )
        tbl.add_section()
        for ua_id, ua_val, first_seen, hits in db.get_new_user_agents_since(0, limit=3):
            tok = _detect_bot_token(ua_val, known_bots=KNOWN_BOTS) or "NewAgent"
            fs_str = str(first_seen or "")
            clean_ua = str(ua_val or "").replace("Mozilla/5.0 ", "")[:44]
            tbl.add_row(
                f"{int(hits or 0):,}",
                Text(f"🆕 #{ua_id} {tok[:18]}", style="bold bright_green"),
                fs_str[:10] or "NEW",
                fs_str[11:19] or "DEBUT",
                "PK RADAR",
                Text(clean_ua, style="dim green"),
            )
    elif mode == "pirates":
        title_str = "🏴‍☠️ ACME CT-LOG PIRATE RADAR & NGINX IDS FOOTPRINT (EXPLOIT PROBES)"
        tbl.add_column("Probes", justify="right", style="bold bright_yellow", width=8, no_wrap=True)
        tbl.add_column("Horizon / Network", style="bold red", width=25, no_wrap=True)
        tbl.add_column("Targeted Door · Exploit Vector · Scanner Signature", ratio=4, no_wrap=True)
        tbl.add_column("Horizontal Bar & Share", width=38, no_wrap=True)
        pirate_cond = """
            (
                p.value LIKE '%.php%'
                OR p.value LIKE '%/wp-%'
                OR p.value LIKE '/.%'
                OR p.value LIKE '%/.env%'
                OR p.value LIKE '%/.git%'
                OR p.value LIKE '/_darcs%'
                OR p.value LIKE '/CVS/%'
                OR p.value LIKE '%/app/etc/local.xml%'
                OR p.value LIKE '%/config/database.yml%'
                OR p.value LIKE '%/config/secrets.yml%'
                OR p.value LIKE '%env%.js'
                OR p.value LIKE '%phpmyadmin%'
                OR p.value LIKE '%/cgi-bin%'
                OR p.value LIKE '%/boaform%'
                OR p.value LIKE '%/actuator%'
                OR p.value LIKE '%/autodiscover%'
                OR p.value LIKE '%/owa%'
                OR p.value LIKE '%..%'
                OR p.value LIKE '%.bak%'
                OR p.value LIKE '%.sql%'
                OR ua.value LIKE '%sqlmap%'
                OR ua.value LIKE '%nikto%'
                OR ua.value LIKE '%nmap%'
                OR ua.value LIKE '%nuclei%'
                OR ua.value LIKE '%zgrab%'
                OR ua.value LIKE '%masscan%'
                OR ua.value LIKE '%wpscan%'
                OR EXISTS (
                    SELECT 1 FROM sqlite_master sm
                    WHERE sm.type = 'table' AND sm.name = 'pirate_logs'
                ) AND EXISTS (
                    SELECT 1 FROM pirate_logs pl
                    WHERE pl.ip_id = l.ip_id AND pl.path_id = l.path_id
                )
            )
        """
        cur.execute(
            """
            SELECT COALESCE(SUM(l.count), 0)
            FROM daily_logs l
            JOIN ips i ON l.ip_id = i.id
            WHERE i.value NOT LIKE '127.%'
              AND i.value NOT LIKE '10.%'
              AND i.value NOT LIKE '192.168.%'
            """
        )
        total_http = int((cur.fetchone() or [1])[0] or 1)
        cur.execute(
            f"""
            SELECT COALESCE(SUM(l.count), 0), COUNT(DISTINCT l.ip_id), COUNT(DISTINCT l.path_id)
            FROM daily_logs l
            JOIN ips i ON l.ip_id = i.id
            JOIN paths p ON l.path_id = p.id
            JOIN user_agents ua ON l.ua_id = ua.id
            WHERE i.value NOT LIKE '127.%'
              AND i.value NOT LIKE '10.%'
              AND i.value NOT LIKE '192.168.%'
              AND {pirate_cond}
            """
        )
        p_tot_row = cur.fetchone() or (0, 0, 0)
        pirate_total = int(p_tot_row[0] or 0)
        pirate_ips = int(p_tot_row[1] or 0)
        pirate_paths = int(p_tot_row[2] or 0)
        pirate_pct = round((pirate_total / max(1, total_http)) * 100.0, 2)
        pirate_horizon_5pct = min(100.0, round((pirate_pct / 5.0) * 100.0, 1))
        tbl.add_row(
            f"{pirate_total:,}",
            Text("🎯 0% → 5.0% IDS HORIZON", style="bold bright_yellow"),
            Text(
                f"Share of {total_http:,} HTTP responses ({pirate_ips:,} Pirate IPs · {pirate_paths:,} exploit paths)",
                style="bold white",
            ),
            f"{_bar(pirate_horizon_5pct, 22, 'red')} [bold bright_yellow]{pirate_pct}% / 5.0%[/bold bright_yellow]",
        )
        tbl.add_section()
        cur.execute(
            f"""
            WITH pirate_hits AS (
                SELECT
                    l.ip_id,
                    l.ua_id,
                    l.path_id,
                    SUM(l.count) AS hits
                FROM daily_logs l
                JOIN ips i ON l.ip_id = i.id
                JOIN paths p ON l.path_id = p.id
                JOIN user_agents ua ON l.ua_id = ua.id
                WHERE i.value NOT LIKE '127.%'
                  AND i.value NOT LIKE '10.%'
                  AND i.value NOT LIKE '192.168.%'
                  AND {pirate_cond}
                GROUP BY l.ip_id, l.ua_id, l.path_id
            ),
            ip_rollup AS (
                SELECT
                    ph.ip_id,
                    SUM(ph.hits) AS total_probes,
                    COUNT(DISTINCT ph.path_id) AS distinct_paths
                FROM pirate_hits ph
                GROUP BY ph.ip_id
                ORDER BY total_probes DESC
                LIMIT 10
            )
            SELECT
                i.value AS ip_str,
                r.total_probes,
                r.distinct_paths,
                (
                    SELECT p2.value
                    FROM pirate_hits ph2
                    JOIN paths p2 ON ph2.path_id = p2.id
                    WHERE ph2.ip_id = r.ip_id
                    ORDER BY ph2.hits DESC
                    LIMIT 1
                ) AS top_path,
                (
                    SELECT ua2.value
                    FROM pirate_hits ph3
                    JOIN user_agents ua2 ON ph3.ua_id = ua2.id
                    WHERE ph3.ip_id = r.ip_id
                    ORDER BY ph3.hits DESC
                    LIMIT 1
                ) AS top_ua,
                COALESCE(
                    (
                        SELECT d.value
                        FROM pirate_logs pl
                        JOIN domains d ON pl.domain_id = d.id
                        WHERE pl.ip_id = r.ip_id
                        ORDER BY pl.count DESC
                        LIMIT 1
                    ),
                    (
                        SELECT d2.value
                        FROM pirate_hits ph4
                        JOIN domain_daily_logs dl2 ON dl2.path_id = ph4.path_id AND dl2.ua_id = ph4.ua_id
                        JOIN domains d2 ON dl2.domain_id = d2.id
                        WHERE ph4.ip_id = r.ip_id
                        ORDER BY dl2.count DESC
                        LIMIT 1
                    ),
                    'mikelev.in'
                ) AS top_domain
            FROM ip_rollup r
            JOIN ips i ON r.ip_id = i.id
            ORDER BY r.total_probes DESC
            """
        )
        p_rows = cur.fetchall()
        max_p = max([int(r[1]) for r in p_rows] or [1])
        for ip_str, probes_cnt, dist_paths, top_path, top_ua, top_dom in p_rows:
            clean_ua = str(top_ua or "-").replace("Mozilla/5.0 ", "")
            if len(clean_ua) > 26:
                clean_ua = clean_ua[:25] + "…"
            clean_path = str(top_path or "/")
            if len(clean_path) > 24:
                clean_path = clean_path[:23] + "…"
            dom_tag = str(top_dom or "mikelev.in").lower()
            vec_txt = Text.assemble(
                (f"[{dom_tag}] ", "bold bright_white"),
                (f"{clean_path} ", "bold bright_yellow"),
                (f"({int(dist_paths)}p) ", "dim white"),
                (clean_ua, "red"),
            )
            share_p = round((int(probes_cnt) / max(1, pirate_total)) * 100.0, 1)
            tbl.add_row(
                f"{int(probes_cnt):,}",
                Text(f"🏴‍☠️ {_mask_ip(ip_str)}", style="bold bright_white on #5a0000"),
                vec_txt,
                f"{_bar((int(probes_cnt) / max_p) * 100.0, 22, 'red')} [bold red]{share_p:>4.1f}% of IDS[/bold red]",
            )
    elif mode == "doors":
        title_str = "🎙️ THE 8-DOOR HONEYBOT FREQUENCY DIAL (CURL -fsSL <DOOR> | LESS)"
        tbl.add_column("Door / Frequency", style="bold bright_white", width=20)
        tbl.add_column("Target Folder", style="bold cyan", width=16)
        tbl.add_column("Focused Value Proposition (Saying More by Saying Less)", style="white", ratio=4)
        for d_name, d_tld, d_folder, d_pitch in DOOR_DIAL_ROWS:
            domain_str = f"{d_name}.{d_tld}"
            tbl.add_row(f"🚪 {domain_str}", d_folder, d_pitch)
    elif mode == "menu":
        import sys as _m_sys
        _m_dir = str(Path(__file__).resolve().parent)
        if _m_dir not in _m_sys.path:
            _m_sys.path.insert(0, _m_dir)
        import content_loader as _cl
        playable_all = _cl.get_jukebox_playable_ids()
        entries = _cl.get_jukebox_menu_entries(limit=12)
        _write_report_speech_snapshot(
            "menu",
            {
                "total_count": len(playable_all),
                "entries": [
                    {
                        "jukebox_index": e["jukebox_index"],
                        "raw_title": e["raw_title"],
                        "spoken_title": e.get("spoken_title") or e["raw_title"],
                    }
                    for e in entries[:4]
                ],
            },
        )
        title_str = f"🎛️ A.I. FISHTANK STORY-TIME MENU ({len(playable_all)} PLAYABLE STORIES — TYPE # IN CHAT)"
        tbl.add_column("Type #", justify="right", style="bold #ffd700", width=8, no_wrap=True)
        tbl.add_column("Topic Tag", style="bold #38bdf8", width=20, no_wrap=True)
        tbl.add_column("Puppet-Theater Story Episode", style="bold bright_white", ratio=4, no_wrap=True)
        tbl.add_column("Full Receipt URL", style="bold #7ee787", width=20, no_wrap=True)
        tbl.add_row(
            "911",
            Text("⚡ 16-LENS OPTICS", style="bold #ffd700"),
            Text("Run a live 911 LLM Optics wire-truth spectrometer check on stream", style="bold bright_yellow"),
            "SunPug.io",
        )
        tbl.add_row(
            "RESTART",
            Text("⏪ REWIND TO TOP", style="bold bright_cyan"),
            Text("Restart the current Story-Time episode from the very beginning", style="bold bright_white"),
            "Live Chat",
        )
        tbl.add_section()
        title_budget = max(32, int((panel_width or 124) - 58))
        for e in entries:
            t_raw = str(e.get("raw_title") or "")
            if len(t_raw) > title_budget:
                t_raw = t_raw[: title_budget - 1] + "…"
            ep_txt = Text.assemble((t_raw, "bold bright_white"), (f" ({e['date']})", "dim white"))
            tbl.add_row(
                str(e["jukebox_index"]),
                str(e.get("ticker_tag") or "STORY-TIME"),
                ep_txt,
                str(e.get("short_url") or f"MikeLev.in/{e['jukebox_index']}"),
            )
    elif mode == "funnel":
        import sys as _f_sys
        for _cand in (Path(__file__).resolve().parents[1], *Path(__file__).resolve().parents[2:4]):
            if (_cand / "imports" / "ascii_displays.py").is_file() and str(_cand) not in _f_sys.path:
                _f_sys.path.insert(0, str(_cand))
        from imports.ascii_displays import compute_ols_velocity, render_sparkline
        title_str = "🧭 14-DAY KAIZEN VELOCITY COMPASS (OLS SLOPE · N HITS · P 24H UNIQUE IPS)"
        tbl.add_column("14d N / P", justify="right", style="bold bright_white", width=15, no_wrap=True)
        tbl.add_column("Directional Counter / Door", style="bold cyan", width=26, no_wrap=True)
        tbl.add_column("14d Sparkline", style="bold bright_green", width=18, no_wrap=True)
        tbl.add_column("OLS Velocity Slope (y = mx + b) & Signal", ratio=4, no_wrap=True)
        has_dm = bool(cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='daily_metrics'").fetchone())
        air_s = db.get_daily_series("curl_airlock", "*", days=14) if has_dm else []
        exe_s = db.get_daily_series("curl_exec", "*", days=14) if has_dm else []
        air_p = db.get_daily_series("curl_airlock", "*", days=14, unique_ips=True) if has_dm else []
        exe_p = db.get_daily_series("curl_exec", "*", days=14, unique_ips=True) if has_dm else []
        less_n = [max(0, a - e) for (_, a), (_, e) in zip(air_s, exe_s)]
        less_p = [max(0, a - e) for (_, a), (_, e) in zip(air_p, exe_p)]
        cmd_n = [v for _, v in db.get_daily_series("yt_chat_cmd", "*", 14)] if has_dm else []
        cmd_p = [v for _, v in db.get_daily_series("yt_chat_cmd", "*", 14, unique_ips=True)] if has_dm else []
        specs = [
            ("🎶 YT ba-BING", [v for _, v in db.get_daily_series("yt_arrive", "*", 14)], [v for _, v in db.get_daily_series("yt_arrive", "*", 14, unique_ips=True)], "Live YouTube +1 viewer arrivals"),
            ("💬 YT Live Chat", [v for _, v in db.get_daily_series("yt_chat", "*", 14)], [v for _, v in db.get_daily_series("yt_chat", "*", 14, unique_ips=True)], "Chat messages / 24h unique chatters"),
            *([("🎛️ YT Jukebox", cmd_n, cmd_p, "Allowlisted MENU / 911 / Story # pulls")] if sum(cmd_n) > 0 else []),
            ("📺 YT -> Web", [v for _, v in db.get_daily_series("yt_referral_human", "*", 14)], [v for _, v in db.get_daily_series("yt_referral_human", "*", 14, unique_ips=True)], "Human YouTube-to-site arrivals"),
            ("📦 brain.zip", [v for _, v in db.get_daily_series("archive_dl", "*", 14)], [v for _, v in db.get_daily_series("archive_dl", "*", 14, unique_ips=True)], "Zero-install AI book archive"),
            ("🔍 curl | less", less_n, less_p, "Stage-1 terminal source inspections"),
            ("⚡ curl | bash", [v for _, v in exe_s], [v for _, v in exe_p], "Stage-2 verified Sun Pug executions"),
            ("🔗 Social Out", [v for _, v in db.get_daily_series("social_out", "*", 14)], [v for _, v in db.get_daily_series("social_out", "*", 14, unique_ips=True)], "First-party /discord & /go/* clicks"),
            ("🧠 RFC 9110 MD", [v for _, v in db.get_daily_series("md_negotiated", "*", 14)], [v for _, v in db.get_daily_series("md_negotiated", "*", 14, unique_ips=True)], "Strict Accept: text/markdown deliveries"),
            ("🏴‍☠️ Pirate IDS", [v for _, v in db.get_daily_series("ids_pirate", "*", 14)], [v for _, v in db.get_daily_series("ids_pirate", "*", 14, unique_ips=True)], "4xx/418 exploit probes unmasked"),
        ] if has_dm else []
        for lbl, nv, pv, note in specs:
            st = compute_ols_velocity(nv)
            c_st = "bold bright_green" if st["slope"] > 0.02 else ("bold red" if st["slope"] < -0.02 else "bold bright_yellow")
            tbl.add_row(
                f"{int(st['total']):,} / {sum(pv):,}",
                lbl,
                render_sparkline(nv, width=14) or "▁" * 14,
                Text.assemble((f"{st['arrow']} {st['slope']:+6.2f}/d ", c_st), (f"(last={int(st['latest'])}, R²={st['r2']:.2f}) · {note}", "white")),
            )
        has_pe = bool(cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pulse_events'").fetchone())
        bundles = db.get_hot_bundles(window_sec=120, days=7, limit=3) if (has_pe and hasattr(db, "get_hot_bundles")) else []
        tbl.add_section()
        if bundles:
            for b in bundles:
                r_lbl = "->".join(f"L{r}" for r in (b.get("rings") or [1])) + (f" +{b['quests']}q" if b.get("quests") else "")
                chain = " -> ".join(f"{s['event']}" + (f"({s['dim']})" if s.get("dim") else "") + (f"@+{s['dt']}s" if s.get("dt") else "") for s in (b.get("steps") or [])[:4])
                tbl.add_row(f"{b['bits']:.1f} bits", Text("🔥 HOT BUNDLE", style="bold #ffd700"), Text(r_lbl, style="bold bright_cyan"), Text(f"[{b['iso'][11:]}] {chain}"[:72], style="bold bright_white"))
        else:
            tbl.add_row("0 / 7d", Text("🔥 HOT BUNDLE", style="bold #ffd700"), Text("armed Δt<=120s", style="dim cyan"), Text("Listening for YT ba-BING + chat <-> brain.zip, curl & side-quests", style="dim white"))
    else:
        cur.execute(
            """
            SELECT COALESCE(SUM(t.count), 0)
            FROM telemetry t
            JOIN ips i ON t.ip_id = i.id
            WHERE i.value NOT LIKE '127.%'
              AND i.value NOT LIKE '10.%'
              AND i.value NOT LIKE '192.168.%'
            """
        )
        total_hits = int((cur.fetchone() or [1])[0] or 1)

        cur.execute(
            """
            SELECT COALESCE(SUM(t.count), 0)
            FROM telemetry t
            JOIN ips i ON t.ip_id = i.id
            WHERE t.served_md = 1
              AND i.value NOT LIKE '127.%'
              AND i.value NOT LIKE '10.%'
              AND i.value NOT LIKE '192.168.%'
            """
        )
        md_reads = int((cur.fetchone() or [0])[0] or 0)
        md_pct = round((md_reads / max(1, total_hits)) * 100.0, 2)
        md_horizon_1pct = min(100.0, round((md_pct / 1.0) * 100.0, 1))
        _write_report_speech_snapshot(
            "overview",
            {
                "total_hits": total_hits,
                "md_reads": md_reads,
                "total_cneg": total_cneg,
                "md_pct": md_pct,
                "top_bots": [
                    (_spoken_bot_label(ua, known_bots=KNOWN_BOTS), int(cnt), round((int(cnt) / max(1, total_cneg)) * 100.0, 1))
                    for ua, cnt in cneg_rows[:4]
                ],
            },
        )

        title_str = "🧠 RFC 9110 MARKDOWN ADOPTION (0% → 1.0% OF HTTP RESPONSES)"
        tbl.add_column("Reads", justify="right", style="bold cyan", width=8, no_wrap=True)
        tbl.add_column("Horizon / Bot Identity", style="bold white", width=25, no_wrap=True)
        tbl.add_column("Denominator Key / Grouped User-Agent Signature", ratio=4, no_wrap=True)
        tbl.add_column("Horizontal Bar & Share", width=38, no_wrap=True)
        tbl.add_row(
            f"{md_reads:,}",
            Text("🎯 0% → 1.0% HORIZON", style="bold bright_cyan"),
            Text(
                f"Share of all {total_hits:,} HTTP responses (not % of UAs · {total_cneg:,} strict Accept: text/markdown)",
                style="bold white",
            ),
            f"{_bar(md_horizon_1pct, 22, 'bright_cyan')} [bold bright_cyan]{md_pct}% / 1.0%[/bold bright_cyan]",
        )
        tbl.add_section()
        max_md = max([int(c) for _, c in cneg_rows[:10]] or [1])
        for ua, cnt in cneg_rows[:10]:
            badge, ident_txt, sig_txt = _format_bot_identity_and_sig(ua, known_bots=KNOWN_BOTS, max_sig_len=50)
            sensor_ident = Text.assemble(("🧠 ", "bold cyan"), ident_txt)
            color = "red" if badge == "🛑" else ("deep_sky_blue1" if badge == "🔷" else "cyan")
            share_of_md = round((int(cnt) / max(1, total_cneg)) * 100.0, 1)
            tbl.add_row(
                f"{int(cnt):,}",
                sensor_ident,
                sig_txt,
                f"{_bar((int(cnt) / max_md) * 100.0, 22, color)} [{color}]{share_of_md:>4.1f}% of MD[/{color}]",
            )

    footer = Text.from_markup(
        "[bold bright_white]🐠🕹️ Pinball:[/bold bright_white] [bold #ffd700]MikeLev.in[/bold #ffd700] "
        "[dim]│[/dim] [bold #38bdf8]💬 Chat:[/bold #38bdf8] [bold bright_white]Type Story #, 911, 418 or TAG ABC[/bold bright_white] "
        "[dim]│[/dim] [bold bright_green]Tools:[/bold bright_green] [bold bright_cyan]SunPug.io[/bold bright_cyan] "
        "[dim]│[/dim] [bold bright_magenta]Discord:[/bold bright_magenta] [bold bright_white]MikeLev.in/discord[/bold bright_white]"
    )
    panel_title = (
        f"[bold bright_cyan]{title_str}[/bold bright_cyan] "
        "[dim]·[/dim] [bold #ffd700]MikeLev.in[/bold #ffd700] "
        "[dim]·[/dim] [bold bright_green]SunPug.io[/bold bright_green]"
    )
    panel_kwargs = {"title": panel_title, "subtitle": footer, "padding": (0, 1)}
    if panel_width is not None:
        panel_kwargs["width"] = int(panel_width)
    return Panel(tbl, **panel_kwargs)


def prerender_station_report_ansi(
    mode="overview",
    width=REPORT_WINDOW_COLUMNS,
    height=REPORT_WINDOW_LINES,
    out_path=None,
):
    """Pre-render the station report centered horizontally and vertically in the Alacritty frame."""
    import io
    from pathlib import Path
    from rich.align import Align
    from rich.console import Console
    safe_mode = "".join(c for c in str(mode or "overview") if c.isalnum() or c in ("_", "-")) or "overview"
    target = Path(out_path) if out_path else Path(f"/tmp/honeybot_report_{safe_mode}.ansi")
    term_w = max(80, int(width))
    term_h = max(24, int(height))
    panel_w = max(60, term_w - (2 * REPORT_H_MARGIN))
    panel = _build_station_report_panel(mode=safe_mode, panel_width=panel_w)
    measure_buf = io.StringIO()
    measure_console = Console(file=measure_buf, force_terminal=True, color_system="truecolor", width=panel_w)
    measure_console.print(panel)
    panel_lines = len(measure_buf.getvalue().splitlines())
    eff_h = max(term_h, panel_lines + (2 * REPORT_V_MARGIN))
    buf = io.StringIO()
    console = Console(file=buf, force_terminal=True, color_system="truecolor", width=term_w, height=eff_h)
    centered = Align.center(panel, vertical="middle", width=term_w, height=eff_h)
    console.print(centered, end="")
    tmp = target.with_suffix(".tmp")
    tmp.write_text(buf.getvalue().rstrip("\n"), encoding="utf-8")
    tmp.replace(target)
    return str(target)


def ensure_station_report_prerendered(
    mode="overview",
    width=REPORT_WINDOW_COLUMNS,
    height=REPORT_WINDOW_LINES,
    max_age=_REPORT_META_TTL_SEC,
):
    """Return a fresh pre-rendered .ansi path, coalescing concurrent pre-warm and window-open callers under one lock."""
    import time
    from pathlib import Path
    safe_mode = "".join(c for c in str(mode or "overview") if c.isalnum() or c in ("_", "-")) or "overview"
    target = Path(f"/tmp/honeybot_report_{safe_mode}.ansi")
    with _REPORT_RENDER_LOCK:
        try:
            if target.is_file() and target.stat().st_size > 0:
                age = time.time() - target.stat().st_mtime
                if age <= float(max_age):
                    if safe_mode not in ("overview", "bimodal", "trapdoor", "menu") or _read_report_speech_snapshot(safe_mode, max_age=max_age):
                        return str(target)
        except OSError:
            pass
        return prerender_station_report_ansi(mode=safe_mode, width=width, height=height, out_path=target)


def render_station_report(mode="overview", hold_seconds=REPORT_WINDOW_CAP_SECONDS):
    """Render a live Python Rich horizontal bar-chart report in an Alacritty overlay window."""
    import time
    from rich.align import Align
    from rich.console import Console
    console = Console()
    term_w = console.size.width or REPORT_WINDOW_COLUMNS
    term_h = console.size.height or REPORT_WINDOW_LINES
    panel_w = max(60, term_w - (2 * REPORT_H_MARGIN))
    panel = _build_station_report_panel(mode=mode, panel_width=panel_w)
    console.clear()
    console.print(Align.center(panel, vertical="middle", width=term_w, height=term_h), end="")
    time.sleep(max(1.0, float(hold_seconds)))


if __name__ == "__main__":
    import sys as _sys
    _mode = _sys.argv[1] if len(_sys.argv) > 1 else "overview"
    render_station_report(mode=_mode, hold_seconds=REPORT_WINDOW_CAP_SECONDS)
