"""
Mock data for TEST_MODE=1 runs.

Every external API call in scraper.py and ai_engine.py returns data from here
instead of hitting a real endpoint. Designed to exercise the full pipeline:
  - 3 profiles that fail rule filter (bot signals)
  - 4 profiles that pass rule filter
    - 2 qualify after AI scoring (score >= 6)
    - 2 don't qualify (score < 6)
  - Context + messages generated for the 2 qualified accounts
"""

import random

# ---------------------------------------------------------------------------
# Apify follower scraper mock
# ---------------------------------------------------------------------------

MOCK_PROFILES = [

    # ── Will FAIL rule filter (default avatar) ───────────────────────────
    {
        "type": "follower",
        "screen_name": "bot_account_99",
        "name": "Bot Account",
        "description": "",
        "followers_count": 12,
        "friends_count": 900,
        "statuses_count": 3,
        "location": "",
        "url": "",
        "entities": {},
        "default_profile_image": True,
        "pinned_tweet_ids": [],
        "status": None,
    },

    # ── Will FAIL rule filter (no bio) ───────────────────────────────────
    {
        "type": "follower",
        "screen_name": "empty_profile_x",
        "name": "Empty Profile",
        "description": "",
        "followers_count": 800,
        "friends_count": 750,
        "statuses_count": 45,
        "location": "New York, NY",
        "url": "",
        "entities": {},
        "default_profile_image": False,
        "pinned_tweet_ids": [],
        "status": {"text": "RT @someoneelse: great content"},
    },

    # ── Will FAIL rule filter (followers < 500) ──────────────────────────
    {
        "type": "following",
        "screen_name": "tiny_creator",
        "name": "Tiny Creator",
        "description": "Building stuff online",
        "followers_count": 210,
        "friends_count": 180,
        "statuses_count": 120,
        "location": "London, UK",
        "url": "https://t.co/tiny123",
        "entities": {
            "url": {"urls": [{"expanded_url": "https://tinycreator.com"}]}
        },
        "default_profile_image": False,
        "pinned_tweet_ids": [],
        "status": {"text": "Starting my creator journey"},
    },

    # ── Will PASS rule filter, AI score LOW (not right ICP) ──────────────
    {
        "type": "follower",
        "screen_name": "fitness_daily_tips",
        "name": "Fitness Daily",
        "description": "Daily fitness tips | Personal trainer | DMs open for coaching",
        "followers_count": 9200,
        "friends_count": 4100,
        "statuses_count": 3800,
        "location": "Miami, FL",
        "url": "https://t.co/fit999",
        "entities": {
            "url": {"urls": [{"expanded_url": "https://fitnessdailytips.com"}]}
        },
        "default_profile_image": False,
        "pinned_tweet_ids": [],
        "status": {"text": "5 exercises to build your core in 10 minutes. Thread below 👇"},
    },

    # ── Will PASS rule filter, AI score LOW (personal brand, face-led) ───
    {
        "type": "follower",
        "screen_name": "markjohnson_ceo",
        "name": "Mark Johnson",
        "description": "CEO @TechStartupXYZ | Ex-Google | Speaker | Building the future of SaaS",
        "followers_count": 28000,
        "friends_count": 1200,
        "statuses_count": 5600,
        "location": "San Francisco, CA",
        "url": "https://t.co/markj",
        "entities": {
            "url": {"urls": [{"expanded_url": "https://markjohnson.io"}]}
        },
        "default_profile_image": False,
        "pinned_tweet_ids": ["1700000000000000001"],
        "status": {
            "text": "Just closed our Series A. Grateful for the team that made this happen."
        },
    },

    # ── Will QUALIFY — faceless brand, digital product, niche audience ───
    {
        "type": "follower",
        "screen_name": "aitools_weekly",
        "name": "AI Tools Weekly",
        "description": (
            "Faceless brand | Curating the best AI tools for solopreneurs "
            "| 14K subs | Free newsletter + paid community"
        ),
        "followers_count": 18400,
        "friends_count": 310,
        "statuses_count": 2100,
        "location": "Online",
        "url": "https://t.co/aitwkly",
        "entities": {
            "url": {"urls": [{"expanded_url": "https://aitoolsweekly.com"}]}
        },
        "default_profile_image": False,
        "pinned_tweet_ids": ["1700000000000000002"],
        "status": {
            "text": (
                "The AI tool stack I use to run a $8K/mo newsletter business "
                "without employees. Full breakdown inside the community."
            )
        },
    },

    # ── Will QUALIFY — faceless brand, plateaued revenue, clear product ──
    {
        "type": "following",
        "screen_name": "nocode_empire",
        "name": "NoCode Empire",
        "description": (
            "Teaching no-code to 22K builders | Sold 400+ copies of my Notion OS "
            "| Working on something bigger. Too busy to do everything."
        ),
        "followers_count": 22100,
        "friends_count": 890,
        "statuses_count": 4300,
        "location": "Remote",
        "url": "https://t.co/ncempire",
        "entities": {
            "url": {"urls": [{"expanded_url": "https://nocodeempire.gumroad.com"}]}
        },
        "default_profile_image": False,
        "pinned_tweet_ids": ["1700000000000000003"],
        "status": {
            "text": (
                "My Notion OS hit $11K in the first month. "
                "Now it does $3K/mo on autopilot while I try to build the next thing. "
                "Should be higher but the funnel is broken."
            )
        },
    },
]


# ---------------------------------------------------------------------------
# Apify tweet scraper mock
# ---------------------------------------------------------------------------

MOCK_TWEETS_BY_HANDLE = {
    "aitools_weekly": [
        "Tested 47 AI tools this month so you don't have to. Here are the 5 that actually stuck.",
        "Most AI newsletters are just link dumps. We write actual breakdowns with use cases.",
        "Just crossed 14,000 subscribers. Built this with 0 ads and 0 paid growth.",
        "The no-code AI stack that replaced my $4,200/mo agency spend. Thread:",
        "Why I keep the brand faceless: it forces the content to be the product.",
        "Our community members are saving 10+ hours/week using the tools we recommend.",
        "Comparing GPT-4o vs Claude for writing tasks. Surprising results.",
        "Newsletter opens are 52% this week. Industry avg is 21%. Here's why.",
        "I turned one viral tweet into a $2,400 week using nothing but Gumroad.",
        "The AI tool stack breakdown our community voted as most useful:",
    ],
    "nocode_empire": [
        "400 copies of Notion OS sold. Most of them in the first 3 weeks.",
        "No-code isn't about the tools. It's about thinking in systems.",
        "My first digital product made $800. I almost quit before I saw that number.",
        "Notion vs Coda for building internal tools — full comparison thread.",
        "Building in public update: new product is 60% done. Funnel is not.",
        "22K followers and my conversion rate is embarrassing. Working on it.",
        "The Notion template that runs my entire business (link in bio).",
        "Why I never show my face: the content compounds, faces don't.",
        "Took 8 months to hit $10K/mo. Took 3 months to plateau there.",
        "Honest revenue update: $3,200 last month. Down from $11K launch month.",
    ],
}

MOCK_PINNED_TWEETS = {
    "1700000000000000002": (
        "We just hit 14,000 newsletter subscribers and launched the AI Tools Community. "
        "Here's everything inside: weekly tool breakdowns, community challenges, "
        "member-only discounts, and a no-code AI automation library. "
        "Join 800+ solopreneurs already inside. Link in bio."
    ),
    "1700000000000000003": (
        "Notion OS — the operating system for solopreneurs. "
        "One Notion workspace that handles your projects, clients, content calendar, "
        "finances, and weekly reviews. $47 one-time. 400+ happy customers. "
        "Link in bio."
    ),
}


# ---------------------------------------------------------------------------
# Cloudflare crawler mock
# ---------------------------------------------------------------------------

MOCK_WEBSITE_CONTENT = {
    "https://aitoolsweekly.com": """
### AI Tools Weekly – The Best AI Tools for Solopreneurs
https://aitoolsweekly.com

# The AI Tool Stack Built for One-Person Businesses

Every week, we test and curate the AI tools that actually move the needle
for solopreneurs — not enterprise fluff, not hype, just tools you can use today.

## What's Inside

**Free Newsletter**
Weekly breakdown of 3-5 AI tools with real use cases, pricing, and who it's for.
14,000 subscribers. 52% open rate.

**AI Tools Community** — $47/mo or $397/year
- Member-only deep dives and walkthroughs
- No-code AI automation library (200+ templates)
- Weekly live Q&A
- Private Discord with 800+ solopreneurs

## Who This Is For

Solopreneurs and indie hackers who want to run lean, automated businesses.
Not for teams. Not for enterprise. For people doing it alone.

## Start Here

Join the free newsletter → get the weekly breakdown
Upgrade to the community → get the full library + live sessions
""",

    "https://nocodeempire.gumroad.com": """
### NoCode Empire
https://nocodeempire.gumroad.com

# Build Your Business Without Code

## Notion OS — $47

The complete operating system for solopreneurs built in Notion.

**What's included:**
- Project and client tracker
- Content calendar (works for X, YouTube, newsletters)
- Weekly review system
- Financial dashboard
- 6 hours of walkthrough videos

400+ copies sold. One-time payment. Lifetime updates.

**[Buy Now — $47]**

---

## The No-Code Builder Community — Coming Soon

Building something bigger for the 22,000 of you who want more than a template.
Join the waitlist to get early access and founding member pricing.

**[Join the Waitlist]**
""",
}


# ---------------------------------------------------------------------------
# Claude mock responses
# ---------------------------------------------------------------------------

MOCK_SCORES = {
    "fitness_daily_tips": {
        "score": 3,
        "qualified": False,
        "ranking_reason": (
            "Personal trainer account with a face-led personal brand. "
            "Not a faceless operator — content is built around the individual. "
            "No digital product visible, only coaching DMs. Wrong ICP entirely."
        ),
    },
    "markjohnson_ceo": {
        "score": 2,
        "qualified": False,
        "ranking_reason": (
            "Classic founder personal brand. Face-led, VC-backed, B2B SaaS focus. "
            "Not a faceless brand operator. Different conversion mechanic entirely. "
            "No digital product for a niche audience."
        ),
    },
    "aitools_weekly": {
        "score": 9,
        "qualified": True,
        "ranking_reason": (
            "Near-perfect ICP fit. Explicitly faceless brand with 18K engaged followers "
            "in a clear niche (AI tools for solopreneurs). Running a paid community at $47/mo "
            "and a newsletter at 52% open rate — this is a real digital product with "
            "an engaged audience. Bio signals they're plateaued and building something "
            "bigger, which is exactly the constraint we solve."
        ),
    },
    "nocode_empire": {
        "score": 8,
        "qualified": True,
        "ranking_reason": (
            "Strong ICP match. Faceless brand, 22K followers, clear digital product "
            "(Notion OS, 400 copies sold). Bio explicitly says they're too busy and "
            "that the funnel is broken — self-diagnosed conversion problem. "
            "Revenue plateaued at $3K/mo down from $11K launch peak. "
            "Waitlist product has no conversion infrastructure yet."
        ),
    },
}

MOCK_WEBSITE_INSIGHTS = {
    "https://aitoolsweekly.com": """
### WHAT THEY SELL
AI Tools Weekly newsletter + paid community ($47/mo or $397/year). Weekly AI tool breakdowns for solopreneurs, plus a library of 200+ no-code automation templates and weekly live sessions.

### WHO THEY SELL TO
Solopreneurs and indie hackers running one-person businesses. Explicitly not for teams or enterprise.

### THEIR CORE PROMISE
Save 10+ hours/week and replace expensive agency spend by using the right AI tools, curated and explained in plain language.

### KEY CLAIMS THEY MAKE
- 14,000 subscribers, 52% open rate
- 800+ community members
- Members saving 10+ hours/week
- Replaced $4,200/mo agency spend for some users

### OFFER / PRICING
Free newsletter (weekly). Paid community: $47/mo or $397/year.

### NOTABLE COPY OR HOOKS
"Not enterprise fluff, not hype, just tools you can use today."

### CONTENT / NICHE FOCUS
AI tools and no-code automation specifically for solopreneurs and one-person businesses.
""",
    "https://nocodeempire.gumroad.com": """
### WHAT THEY SELL
Notion OS — a $47 one-time Notion template that serves as a complete operating system for solopreneurs (projects, clients, content, finances, weekly reviews). Also building a no-code community (waitlist stage).

### WHO THEY SELL TO
Solopreneurs using Notion to run their business. The 22K follower base is no-code builders.

### THEIR CORE PROMISE
Run your entire business from one Notion workspace — one-time purchase, no recurring fees.

### KEY CLAIMS THEY MAKE
- 400+ copies sold
- Lifetime updates included
- Includes 6 hours of walkthrough videos
- One-time $47 payment

### OFFER / PRICING
Notion OS: $47 one-time. Community product: coming soon, waitlist open.

### NOTABLE COPY OR HOOKS
"The operating system for solopreneurs." Waitlist framing for the community product implies upcoming launch.

### CONTENT / NICHE FOCUS
No-code tools and systems for solopreneurs, primarily Notion-based workflows.
""",
}

MOCK_MESSAGES = {
    "aitools_weekly": {
        "messages": [
            "Hey",
            "What's good",
            "Dig what you're building with AI Tools Weekly",
            "When you say the community is for solopreneurs — you guys do the curation yourself or is it member-driven?",
            "800 members at $47/mo is solid",
            "You remote full-time or?",
            "Should hit you up properly soon",
        ],
        "insights_used": [
            "800 member community at $47/mo",
            "Faceless brand positioning",
            "Solopreneur niche",
        ],
        "insights_saved": [
            "14K newsletter subscribers",
            "52% open rate",
            "No-code automation library",
        ],
    },
    "nocode_empire": {
        "messages": [
            "Hey",
            "NoCode Empire caught my attention",
            "400 copies of the Notion OS — that launch must've been wild",
            "When you say the funnel is broken, you mean the cold traffic side? Or the upsell?",
            "Or?",
            "Remote full-time?",
            "Solid niche btw",
        ],
        "insights_used": [
            "400 copies sold, revenue plateau",
            "Bio explicitly says funnel is broken",
            "Waitlist community product",
        ],
        "insights_saved": [
            "22K followers",
            "Notion OS $47 price point",
            "6 hours of walkthrough videos",
        ],
    },
}


# ---------------------------------------------------------------------------
# Public accessors used by scraper.py and ai_engine.py
# ---------------------------------------------------------------------------

def get_profiles() -> list[dict]:
    return MOCK_PROFILES


def get_tweets(username: str) -> list[str]:
    return MOCK_TWEETS_BY_HANDLE.get(username, [
        "Building in public.",
        "Working on something new.",
        "Consistency is the key.",
    ])


def get_pinned_tweet(tweet_id: str) -> str:
    return MOCK_PINNED_TWEETS.get(
        str(tweet_id),
        "No pinned tweet content available in mock data.",
    )


def get_website_crawl(url: str) -> str:
    # Normalize URL to match mock keys
    for key, content in MOCK_WEBSITE_CONTENT.items():
        if key in url or url in key:
            return content
    return "# Mock Website\n\nThis site sells digital products to online creators."


def get_score(handle: str) -> dict:
    return MOCK_SCORES.get(handle, {
        "score": 4,
        "qualified": False,
        "ranking_reason": "No mock score defined for this handle — defaulting to not qualified.",
    })


def get_website_insights(url: str) -> str:
    for key, insights in MOCK_WEBSITE_INSIGHTS.items():
        if key in url or url in key:
            return insights
    return "### WHAT THEY SELL\nDigital products for online creators.\n\n### WHO THEY SELL TO\nOnline creators and solopreneurs."


def get_messages(handle: str) -> dict:
    return MOCK_MESSAGES.get(handle, {
        "messages": [
            "Hey",
            "Saw what you're building",
            "Looks interesting",
            "How's it going so far?",
        ],
        "insights_used": ["profile bio"],
        "insights_saved": [],
    })
