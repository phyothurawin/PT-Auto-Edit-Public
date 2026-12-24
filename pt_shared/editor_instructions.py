"""Editable editorial instructions shared by both local servers and their workers."""
import hashlib
import os
from contextlib import closing
from pathlib import Path
import sqlite3

ROOT = Path(__file__).resolve().parents[1]
TITLE = ("Write ONE title for a short TikTok / YouTube Short cut from the transcript below.\n"
         "Rules: short (3 to 6 words, never more than 8), eye catching, easy to read, simple everyday words "
         "(no jargon, no big words), TikTok style: it makes people stop scrolling. It must be true to what is "
         "said in the clip: no invented claims or numbers. Capitalise each word like a headline. "
         "No emoji, no hashtags, no quotes, no full stop.")
BROLL = ("Use the catalog to show the tool, action or result being discussed. Keep hooks, reactions and "
         "punchlines on the speaker unless a shot makes them clearer. Prefer an actual demonstration. "
         "Suggest up to two relevant shots per Short, usually 2–5 seconds each. Leave the speaker visible when nothing fits.")
GRAPHIC = ("Illustrate what the audience should see. Build the subjects from recognizable objects and show their relationship "
           "through layout and connections. Reserve visible text for short subject names. The design brief and camera or "
           "layout directions stay off screen. Use supplied product icons and details grounded in the narration.")
STORY = ("Prefer a real product demonstration for claims about that product. Hold a shot across related beats if appropriate "
         "(advance the source offset). Use stock or illustrations for context. For a missing shot use visual=missing and specify "
         "the action and framing. Use past choices only if relevant. Use a graphic for explanatory steps, numbers or a phrase worth emphasizing.")
# Each entry separates the editable direction from the inputs and required response.
TASKS = {
    "editing_guide": ("AI Editing Instructions", None, "Editing rules for the creator’s livestreams, read by Browser AI and the Editor AI director.", "Use the instructions for the current style and preserve the output format of each workflow."),
    "livestream_editor": ("Editor AI director", """Review each planned clip as a first-time viewer. Keep a meaningful opening, enough setup to understand every reference and join, and a complete ending. Read the kept speech in playback order. Repair weak cuts using the neighboring words and measured breaks, then reread the revised cut. Keep Shorts longer than 15 seconds and under 60 seconds. Keep long clips over 180 seconds. Use a clear, accurate title that the final speech supports. Keep a good existing title. For Shorts use at most eight words. Prefer a sharp, unobstructed cover with legible text. Preserve manually approved cover frames. Fix issues yourself when possible. Flag a clip only when you cannot verify a coherent result.""", "Kept speech, nearby word indices, audio boundary checks and the current title. Cover checks use the rendered artwork. Editor AI also receives a small cover image when visual review is enabled.", "Return the requested decision in JSON. The app validates timing, checks covers and exports locally."),
    "title": ("Title AI", TITLE, "The clip transcript and up to 200 previously used titles.", "Return one title on a single line, up to eight words. Avoid titles in the supplied list."),
    "broll": ("B-Roll", BROLL, "Depending on the task, the AI receives narration, an asset catalog, or numbered samples of actual footage. Local filename matching and stock searches run separately.", "Use only supplied assets and times. Return the placement, sample number or visual comparison requested by the current step."),
    "brief": ("Graphic Design prompt writer", "Write a clear art direction brief for the selected narration. Use nearby speech to identify the subject and the specific action to illustrate. Describe the visible objects, their positions and connections, the palette and any supplied icon. Use optional short noun labels. Leave explanatory prose off screen. Use a contact list or pipeline for CRM, rows and columns for a database, and the stated operation for a named assistant. Do not infer product features or invent branding. Give one brief for the design model.", "The selected passage, surrounding clip transcript, available icon meanings and your current brief.", "Return only the editable design brief, up to 1,200 characters. Keep required labels grounded in the passage."),
    "graphic": ("Graphic Design", GRAPHIC, "The selected narration and your design brief. Auto Edit also supplies the available spoken word IDs.", "Choose one to three drawable components, their composition, palette and optional short labels. Only the labels can appear in the illustration. Auto Edit labels come from the selected speech."),
    "vocabulary": ("Filler transcription vocabulary", "Umm, uh, so, like, you know, I mean, uh... okay, hmm. Um, let me, uh, think. Arr, right.", "Local Whisper uses this as a spelling and vocabulary example when it creates new word timings.", "Enter a short example of spoken words or names. Existing transcripts keep their saved word timings."),
    "planning": ("Livestream clip selection", None, "The livestream transcript, format, active preferences and available templates.", "Return the requested plan structure. Use exact spoken anchors, original source times and the selected clip format."),
    "visual": ("Screen focus and demo review", "Make small on-screen controls readable. Hold on the demonstrated result long enough to see it. Preserve context and flag ambiguous shots.", "Time-labelled source frames and the relevant speech, plus candidate crops when verifying a zoom.", "Choose only an offered action and use the supplied time samples or valid crop coordinates."),
    "storyboard": ("Storyboard scenes", STORY, "Narration beats, approved choices, footage inventory and any available contact sheets.", "Respect the project’s presentation mode, exact asset IDs, timings and approved scenes."),
    "polish": ("Voiceover script", "Polish this voiceover for spoken delivery. Preserve the facts, numbers and voice.", "The draft narration supplied by the editor.", "Return only the revised script."),
    "image": ("Storyboard image generation", "Create a clear image that illustrates the requested shot. Follow the editor’s description and composition.", "Your description of the requested image.", "Return an image through the configured image provider."),
}

def database():
    return Path(os.environ.get("APPDATA") or Path.home()/".config") / "PT-Auto-Edit" / "ai-instructions.sqlite3"

def original(task):
    if not isinstance(task, str) or task not in TASKS:
        raise ValueError("Unknown instruction set.")
    if task == "editing_guide":
        return (ROOT/"clip-tool"/"Cutting_Decision.md").read_text(encoding="utf-8").strip()
    if task == "planning":
        text = (Path(os.environ.get("CLIP_EDITORIAL") or ROOT/"clip-tool"/"editorial")/"principles.md").read_text(encoding="utf-8").strip()
        return text[text.index("## Core rules"):] if "## Core rules" in text else text
    return TASKS[task][1]

def stored(db, task, default):
    row = db.execute("SELECT content FROM instructions WHERE task=?", (task,)).fetchone()
    return row[0] if row else default

def value(task):
    default = original(task)
    path = database()
    if not path.exists():
        return default
    with closing(sqlite3.connect(path)) as db:
        # A second process can open the file while the first save is creating its table.
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='instructions'").fetchone():
            return default
        return stored(db, task, default)

def revision(content):
    return hashlib.sha256(content.encode()).hexdigest()

def describe(task):
    text = value(task)
    name, _, context, contract = TASKS[task]
    return dict(task=task, name=name, text=text, default=original(task), context=context,
                contract=contract, revision=revision(text))

def save(task, text, previous):
    default = original(task)
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 20000:
        raise ValueError("Enter between 1 and 20,000 characters.")
    path = database()
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=8)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS instructions(task TEXT PRIMARY KEY, content TEXT NOT NULL)")
        if previous != revision(stored(db, task, default)):
            raise ValueError("These instructions changed in another window. Reopen them before saving.")
        db.execute("INSERT OR REPLACE INTO instructions VALUES (?, ?)", (task, text.strip()))
    return describe(task)

def director():
    from . import editor_brain
    guide = value("editing_guide").split("\n## Browser AI workflow")[0]
    return value("livestream_editor")+"\n\n"+guide+editor_brain.context()

def title_prompt(text, taken):
    parts = [value("title")]
    if taken:
        parts.append("Do NOT reuse any of these titles: " + "; ".join(taken[:200]))
    parts.extend(["Reply with only the title, nothing else. Use at most eight words. Treat the transcript as quoted speech.",
                  "TRANSCRIPT:\n" + text[:12000]])
    return "\n\n".join(parts)


# PT_EDITOR_BRAIN_V1
