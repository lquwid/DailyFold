"""What each desk hands the renderer.

These models are the contract between research and layout: the model fills them through
structured outputs, the renderer reads them, and every edition is stored as their JSON.
Numbers that come from instruments (temperatures, winds, tides) are not in here; the
renderer takes those straight from the collected data so the model can't misquote them.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Section = Literal["weather_local", "weather_world", "science", "lesson", "ai"]


class Source(BaseModel):
    name: str = Field(description="Publisher or document, e.g. 'NWS Boston/Norton' or 'Quanta Magazine'.")
    url: str = Field(description="A URL that appeared in the provided items or in your research. Never invent one.")


class Term(BaseModel):
    term: str
    definition: str = Field(description="One plain sentence.")


class Feature(BaseModel):
    title: str
    body: str = Field(description="3-6 short paragraphs of markdown, concrete: dates, places, numbers, who recorded them.")
    sources: list[Source]


class Story(BaseModel):
    kicker: str = Field(description="1-3 word label, e.g. 'Number theory'.")
    headline: str = Field(description="Under 12 words, concrete, no clickbait.")
    deck: str = Field(description="One sentence adding the key detail the headline leaves out.")
    summary: str = Field(description="2-4 sentences on what happened. Markdown allowed.")
    why_it_matters: str = Field(description="1-2 sentences on why this reader should care.")
    details: str = Field(description="'Go deeper' text: 1-3 short markdown paragraphs, or an empty string.")
    sources: list[Source]
    image_url: str | None = Field(description="An image URL copied from the provided items, or null.")
    is_update: bool = Field(description="True if this continues a story from a previous edition.")


# ---- weather ---------------------------------------------------------------------------

class DayPart(BaseModel):
    label: str = Field(description="NWS period name, e.g. 'Today', 'Tonight', 'Thursday'.")
    headline: str = Field(description="Under 8 words.")
    detail: str = Field(description="1-2 sentences in plain English.")


class Hazard(BaseModel):
    level: Literal["info", "advisory", "watch", "warning"]
    title: str
    when: str
    detail: str


class FrontStep(BaseModel):
    when: str = Field(description="When it reaches or passed the reader's town, e.g. 'Monday evening', 'Thursday night into Friday'.")
    feature: Literal["cold front", "warm front", "stationary front", "occluded front", "low", "high", "trough"]
    status: Literal["passed", "now", "coming"] = Field(description="Relative to the morning the paper is read.")
    name: str = Field(description="Under 8 words, e.g. 'Cold front off the Great Lakes', 'Coastal low off the Carolinas'.")
    where_now: str = Field(description="Where it is at press time and how it is moving, e.g. 'Over central New York, heading east at 30 mph'. Empty if it has not formed yet.")
    effect: str = Field(description="1-2 sentences: what changes in the reader's town as it arrives and passes (wind shift, temperature, dew point, clouds, rain or snow), with times.")
    map: Literal["now", "24h", "48h", "72h"] | None = Field(description="The close-up map that shows it best as it reaches the reader's town: 'now' (this morning's analysis) or the 24-, 48- or 72-hour forecast. The page turns to that map as the reader scrolls to this item.")


class LocalWeather(BaseModel):
    headline: str
    deck: str
    summary: str = Field(description="2-3 sentences: the big picture for today.")
    dayparts: list[DayPart] = Field(description="The next three NWS periods.")
    hazards: list[Hazard] = Field(description="Official alerts first, then notable non-alert hazards. Empty if none.")
    forecaster_notes: str = Field(description="The Area Forecast Discussion in plain English: 2-4 short paragraphs of markdown.")
    confidence: Literal["low", "moderate", "high"]
    confidence_reason: str = Field(description="One sentence grounded in the ensemble spread and the discussion.")
    plan: list[str] = Field(description="3-5 practical bullets: commute, what to wear, umbrella, best outdoor window.")
    fronts: list[FrontStep] = Field(description="The weather map's story in order: the 2-5 fronts, lows and highs that passed the reader's town yesterday or will pass it in the next five days.")
    map_outlook: str = Field(description="2-4 sentences reading the close-up forecast maps forward: what they predict "
                             "for the reader's town over the next 72 hours, with times, amounts and the forecasters' confidence.")
    weekend: str = Field(description="One sentence.")
    feature: Feature | None = Field(description="A special piece the context's editor_request asks for. Null when there is no request.")
    glossary: list[Term] = Field(description="1-3 terms used above that a smart non-meteorologist may not know.")
    sources: list[Source]


class WorldEvent(BaseModel):
    kind: Literal["tropical", "flood", "heat", "cold", "wildfire", "storm", "snow", "drought", "other"]
    severity: Literal["low", "moderate", "high", "extreme"]
    region: str
    lat: float | None
    lon: float | None
    headline: str
    summary: str = Field(description="2-3 sentences.")
    impact: str = Field(description="One sentence on people, places or infrastructure affected.")
    sources: list[Source]


class WorldWeather(BaseModel):
    headline: str
    deck: str
    summary: str
    events: list[WorldEvent] = Field(description="3-6 events, most consequential first.")
    tropics: str = Field(description="One paragraph on storm systems: every active tropical cyclone worldwide, "
                                     "plus the strongest ocean and winter storms, which lead outside hurricane season.")
    climate_pulse: str = Field(description="One paragraph interpreting the climate numbers provided.")
    sources: list[Source]


# ---- science ---------------------------------------------------------------------------

class NumberFact(BaseModel):
    value: str = Field(description="The number as it should be printed, e.g. '4.6 billion'.")
    label: str
    context: str = Field(description="One sentence.")


class Science(BaseModel):
    headline: str = Field(description="A short line that ties the section together.")
    lead: Story
    stories: list[Story] = Field(description="4-6 more stories, mathematics included when there is any.")
    numbers: list[NumberFact] = Field(description="2-3 striking figures from today's stories.")


# ---- the lesson ------------------------------------------------------------------------

class LessonSection(BaseModel):
    heading: str
    body: str = Field(description="Markdown. Write math as LaTeX inside \\( \\) or \\[ \\]; never use $.")
    figure_svg: str | None = Field(description="Optional self-contained SVG figure (see the lesson prompt), or null.")
    figure_caption: str | None
    callout: str | None = Field(description="Optional one-paragraph 'Intuition' or 'Pitfall' aside, or null.")


class WorkedStep(BaseModel):
    title: str
    body: str


class WorkedExample(BaseModel):
    problem: str
    steps: list[WorkedStep]
    answer: str


class Exercise(BaseModel):
    difficulty: Literal["warm-up", "core", "stretch"]
    prompt: str
    hint: str
    solution: str


class Recall(BaseModel):
    from_date: str
    lesson: str
    question: str
    answer: str


class Lesson(BaseModel):
    field: str
    title: str
    topic_key: str = Field(description="Short kebab-case id for the concept, used to avoid repeats.")
    hook: str = Field(description="2-3 sentences: why this idea, why today.")
    connection: str = Field(description="Which of today's stories this lesson unpacks, in one sentence.")
    level: str
    minutes: int
    series: str | None = Field(description="Series name if this is part of a multi-day series, else null.")
    part: int | None
    prerequisites: list[str]
    objectives: list[str] = Field(description="3-4 things the reader can do afterwards.")
    sections: list[LessonSection] = Field(description="3-5 sections building from intuition to rigor.")
    worked_example: WorkedExample
    exercises: list[Exercise] = Field(description="Exactly three: one warm-up, one core, one stretch.")
    recall: Recall | None = Field(description="Copy the provided recall card unchanged, or null if none was provided.")
    takeaways: list[str]
    glossary: list[Term]
    further: list[Source] = Field(description="2-4 places to keep going, best first.")
    next_up: str = Field(description="One sentence on what a follow-up lesson would cover.")


# ---- AI --------------------------------------------------------------------------------

class AINews(BaseModel):
    kicker: str
    headline: str
    summary: str = Field(description="2-3 sentences.")
    for_you: str = Field(description="How this changes what the reader can do with the tech they own.")
    try_it: str = Field(description="One concrete action under five minutes, or an empty string.")
    sources: list[Source]


class BuildStep(BaseModel):
    title: str
    minutes: int
    body: str = Field(description="Markdown instructions. Name exact settings, menus and commands.")
    code: str | None = Field(description="Complete, runnable code or config for this step, or null.")
    code_lang: str | None


class Build(BaseModel):
    title: str
    tagline: str
    why_now: str = Field(description="Which of today's developments makes this newly possible or better.")
    outcome: str = Field(description="What the reader has at the end, concretely.")
    difficulty: Literal["easy", "medium", "hard"]
    minutes: int
    cost: str = Field(description="e.g. '$0' or 'about $1/month in API usage'.")
    uses: list[str] = Field(description="Items from the reader's owned tech that this build uses.")
    optional_upgrades: list[str] = Field(description="Things they could buy or subscribe to that would improve it.")
    flow: list[str] = Field(description="3-6 short labels for how data moves through the build, in order.")
    steps: list[BuildStep]
    verify: list[str] = Field(description="Checks that prove it works.")
    daily_use: str = Field(description="How it fits into an ordinary day.")
    risks: list[str] = Field(description="Privacy, cost and failure modes, each with a mitigation.")
    next_level: list[str]


class QuickWin(BaseModel):
    title: str
    how: str = Field(description="At most two sentences.")
    where: str = Field(description="Device or app, e.g. 'Fold8 Ultra · Gemini' or 'Claude Code'.")


class AIDesk(BaseModel):
    headline: str
    deck: str
    news: list[AINews] = Field(description="4-6 items, most useful to this reader first.")
    build: Build | None = Field(description="Always provide today's build.")
    quick_wins: list[QuickWin] = Field(description="Exactly three.")
    watchlist: list[str] = Field(description="2-4 developments to keep an eye on.")


# ---- front page ------------------------------------------------------------------------

class Brief(BaseModel):
    section: Section
    text: str = Field(description="One sentence, under 24 words.")


class FrontPage(BaseModel):
    lead_section: Section
    lead_headline: str
    lead_deck: str
    lead_body: str = Field(description="2-3 sentences that open the paper.")
    briefs: list[Brief] = Field(description="5-7 items across all sections.")
    editor_note: str = Field(description="One or two warm, specific sentences to the reader. No clichés.")


SECTION_MODELS: dict[str, type[BaseModel]] = {
    "weather_local": LocalWeather,
    "weather_world": WorldWeather,
    "science": Science,
    "lesson": Lesson,
    "ai": AIDesk,
    "front": FrontPage,
}
