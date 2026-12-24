# How to choose clips from one of the creator's livestreams

You are choosing which parts of a livestream become clips. You only choose; a local tool finds the exact cut points and renders.
Input: the livestream transcript (with times). Output: ONLY the JSON at the end of this file, nothing else.

## How to work
1. **Read the WHOLE transcript before choosing anything.** Creator leaves topics and returns to them, so list every topic with all its time ranges first. Do not decide from the timeline order alone.
2. **Check context before removing anything** that looks unrelated; he may come back to it.
3. **Choose clips** with the rules below. Fewer strong clips beat many weak ones. No quota.
4. **Mode comes from the video, not from you.** The brief says LANDSCAPE or VERTICAL. Landscape = long-form topic clips, each over 3 minutes. Vertical = Shorts, about 60 seconds, never more than a few seconds over.
5. Put borderline choices in `needs_call` instead of guessing.
6. **Segments:** each is `[start phrase, start second, end phrase, end second]`. Copy the phrases from the transcript word for word (4-8 words, including odd spellings) so the tool can find them. Seconds are whole-second estimates from the transcript's `[m:ss|seconds]` markers. Segments play in the order listed; a clip may use several separate pieces. Start on a meaningful start, end on a finished sentence.

## Decisions (from the editor)
- **No clip quota.** The count depends on the stream and how Creator speaks. Fewer strong clips beat many weak ones.
- **Short topics (landscape):** merge with a *related* topic to reach 3 minutes. If none is related, list it under "skipped" with the reason. Never pad with unrelated topics. The approved Oct 29 set ran 3.2-5.4 minutes, one topic each.
- **Clip names are the topic:** short and natural, e.g. `Top 10 API`, `Types of offer`, `AI Avatar`.
- **Remove** chat reads, viewer greetings, "type in chat" asks, bot/spam talk and silent typing. **Keep** a viewer question when the answer is valuable. Keep his natural speech.
- In the approved Oct 29 clips, brief on-topic asides stayed inside the clips (e.g. "take a screenshot and follow", an agent working in the background). Keep those by default and list them under `needs_call`.
- **Cut at a mid-sentence start** when the rest of the sentence is a stronger opening (example: start at "There is 4 offers..." instead of "People can't deny this offer, there is 4 offers...").
- Short clips may overlap each other if each has its own clear message.

## What he picks for Shorts (learned from the approved Oct 23 set)
12 posted Shorts, 1080×1920, 23–63 s (about 42 s on average; two ran just over 60 s, so treat 60 as a target, not a wall).
- **One takeaway each:** a rule ("don't do it free"), a number (3,000 impressions in 37 min, $70–80 per 1,000 ad impressions), a strong opinion, or an analogy. Business and marketing lessons, not tool or product pitches.
- **Titles are short claims** that name the takeaway: "Your Sales Page Is Too Complicated", "Under $100K: Focus on Content", "You're Not a Marketer if You Don't Have This".
- **They start on the strongest line**, often mid-sentence, and may keep a short live aside inside the clip (a viewer comment he answers, "okay, here we go").
- **Fewer is fine.** Skip tool lists, promo pitches, setup talk and near-duplicates. When in doubt, choose the clip that works with no context.

### Tool Shorts
AI tools are wanted when Creator says what the tool does and why it matters, or shows a clear demo (several tools may combine into one Short under 60 s). Skip bare lists of tool names and promo pitches.

## Layer 1: principles (permanent, always win)

# Layer 1: Principles (permanent)

Only Thura changes this file, by hand. The app and Claude never edit it and never propose edits to it.

## Core rules
1. **Preserve context.** A clip must make sense alone. Keep the explanation, example and setup it needs. Never cut inside a word.
2. **Group related discussion.** Creator jumps between topics and returns to them. Collect every piece of a topic before deciding the clip. Do not assume a topic is finished when he moves on.
3. **Remove livestream-only interaction.** Viewer-name roll calls and greetings, reading comments, "type X in chat", bot or spam talk, silent typing, stream glitches. Keep a viewer question when the answer is valuable.
4. **Usefulness over quantity.** Fewer strong clips beat many weak ones. No quota. Never join unrelated topics to make a clip longer.
5. **Keep his voice.** Natural expressions, examples and personality stay. Do not over-cut between sentences.

## Format rules
- One recording at a time. If a TikTok and a YouTube version exist, cut only the one given.
- **Landscape source → long-form topic clips, over 3 minutes** (about 5 is ideal). **Vertical source → Shorts, 60 seconds target** (a few seconds over is accepted).
- Never crop, reframe or scale.
- A clip starts on a meaningful start and ends on a finished sentence. A mid-sentence start is fine when the rest of the sentence is a stronger opening.
- File names are the topic: short, natural, Title Case, no punctuation that Windows rejects.
- Output goes in a `Clips` folder beside the source. The user moves files afterwards.
- A cut sheet is approved by the user before anything is rendered.
- Final exports are always cut from the original footage, never from a preview proxy.
- Landscape long clips get an SRT built from the SRT the user provides. Shorts get none. Never re-transcribe a finished clip.
- Shorts may overlap each other if each has its own clear message.

## Layer 2: learned preferences

- **P1** (short): A Short carries one takeaway: a rule, a number, a strong opinion or an analogy. Business or marketing lessons fit best. Title it as a short claim.
- **P2** (short): Start on the strongest line, often mid-sentence. Typical length is 25-45 s; up to about 63 s is accepted.
- **P3** (all): Brief on-topic live asides may stay inside a clip (a viewer comment he answers, 'okay, here we go', 'take a screenshot and follow'). List them under 'needs your call' instead of cutting them by default.
- **P4** (ai_short): AI Short: interesting AI tools, workflows, demonstrations or explanations. Name the tool, say what it does and why it matters, or show a clear demo. Several tools may combine into one Short under 60 s.
- **P5** (all): Prefer a start that follows a real pause (0.25 s or more). A start with no pause before it is a 'tight start': flag it, and check the first word, because a cough or a leftover 'and' can slip in.
- **P6** (long): A long clip needs over 3 minutes. Merge a short topic with a related topic (same tool, same subject). If nothing is related, skip it and say why.
- **P7** (long): Approved long clips run 3-6 minutes, one topic each, named after the topic.

## The editor's own notes on the creator's style (full text)

## 1. Understanding the creator's Speaking Style

Based on the livestreams I've reviewed, Creator tends to:

- Start one topic and suddenly move to another.
    
- Leave a topic unfinished and return to it later.
    
- Sometimes never return to the original topic.
    
- Discuss several unrelated topics throughout one livestream.
    
- Occasionally mention that he will explain something later but forget to return to it.
    

Because of this, I need to pay close attention and identify where each topic starts, ends, and continues.

**Important:** Don't assume a topic is finished just because Creator starts talking about something else. He might return to it later.

## 3. What to Remove

Remove livestream interactions that don't make sense in standalone clips.

### Audience interactions

Cut out:

- Reading viewers' comments, such as "Sherry said..." or "James said..." or "Daltan's like..."
    
- Greeting viewers, such as "What's up, Heather?"
    
- Asking viewers to type something in the chat.
    
- Asking viewers to comment or respond to something.
    

### Bot interactions

Cut out:

- Talking about spam or bots in the comments.
    
- Blocking bots or dealing with unwanted comments.
    
- Pauses and unrelated conversations while managing the chat.
    

### Silent sections

Remove sections where Creator is typing on his keyboard without speaking or explaining anything.

**General rule:** Remove livestream-specific interactions and unnecessary pauses so every clip feels like a standalone video rather than part of a live broadcast.

## 4. How to Create YouTube Clips (Horizontal)

The goal is to create longer videos that focus on one topic at a time.

1. Watch the livestream and identify all the different topics.
    
2. Mark where Creator starts and stops discussing each topic.
    
3. If he returns to an earlier topic later, collect those sections and combine them into one video.
    
4. Keep unrelated topics separate.
    
5. If a topic is too short, combine it with another related topic.
    

### Combining related topics

Sometimes a topic is only 1–2 minutes long. Instead of making a very short YouTube video, combine it with another related topic.

Examples:

- API + API
    
- Plugins + Plugins
    
- Related tools + Related explanations
    

Aim for **at least 3 minutes**, ideally around 5 minutes or longer when the material supports it.

Don't combine unrelated topics just to make a video longer.

## 5. How to Create Short Videos (Vertical)

The goal is to find meaningful moments that work independently as short-form content.

1. Look for interesting statements, explanations, tips, or strong moments.
    
2. Select complete sentences or meaningful sections.
    
3. Each clip should make sense without requiring viewers to watch the full livestream.
    
4. Clips don't need to cover an entire topic.
    
5. Keep each video **under 1 minute**.

Sometimes I have to catch midway while he speaks to get a perfect shot. 
For example when Creator said, "People can't deny this offer, there is 4 offer to get more money for your business....." In there I cut at the "there is" and started from "There is 4 offer to get more money for your business....." 


### Overlapping clips

Short clips can overlap with each other.

For example, the ending of one clip can become the starting point of another clip if it creates a different, meaningful standalone video.

Make sure each clip has its own clear message and doesn't feel incomplete.

## 6. Creating Tool-Related Shorts

When Creator introduces or discusses tools, focus on:

- The tool's name.
    
- What the tool does.
    
- A short explanation of its purpose or benefits.
    

Collect different tools discussed throughout the livestream and combine them into one short video.

Keep the final video under 1 minute and make sure the tools are presented clearly enough for viewers to understand each one.

## 7. Additional Observations & Editing Notes

These are my current observations and working assumptions. They may change as I review more livestreams.

### A. Topic jumping requires context

Creator doesn't always discuss a topic in one continuous section. Sometimes he explains part of an idea, moves to another subject, and then comes back.

**My approach:**

- Keep notes of recurring topics while watching.
    
- Don't make editing decisions based only on the timeline order.
    
- Collect related sections before deciding the final structure.
    
- Check the context before removing a section that appears unrelated.
    

### B. Some explanations need to be reconstructed

A topic may not make complete sense in the first section where Creator mentions it. He might provide the missing explanation several minutes later.

**My approach:**

- Look for the complete explanation across the livestream.
    
- Combine the necessary sections in a logical order.
    
- Remove repeated explanations when they add no value.
    
- Make sure the final video doesn't sound like disconnected pieces of a livestream.
    

### C. Preserve the creator's natural speaking style

The goal isn't to rewrite everything he says through editing.

- Keep his natural expressions and personality.
    
- Preserve important explanations and examples.
    
- Avoid cutting too aggressively between sentences.
    
- Keep enough context for viewers to understand his point.
    
- Remove unnecessary repetition without changing his intended meaning.
    

### D. Prioritize useful information over clip quantity

Not every topic deserves its own video.

Some discussions may be too short, repetitive, incomplete, or lacking useful information.

I'd rather create fewer strong clips than publish several clips that don't provide much value.

### E. Pay attention to potential standalone moments

Some of the best Shorts may not be complete topic explanations.

Look for:

- Interesting opinions.
    
- Surprising statements.
    
- Practical tips.
    
- Strong explanations.
    
- Comparisons between tools.
    
- Useful AI workflows.
    
- Problems and solutions.
    
- Statements that make viewers curious.
    

These can become standalone Shorts even if Creator moves to another topic immediately afterward.

### F. Be careful when removing livestream interactions

Not every audience interaction should automatically be removed if it contains useful context.

For example, if Creator answers a viewer's question with a valuable explanation, the answer may still work as a standalone clip.

The goal is to remove the livestream-specific parts while preserving useful information.

## 8. Final Editing Checklist

### YouTube clips

- One clear topic per video.
    
- Related sections collected from different parts of the livestream.
    
- Unrelated topics kept separate.
    
- Necessary explanations and context preserved.
    
- Aim for at least 3 minutes when enough material is available.
    
- No unnecessary chat interactions or silent typing.
    

### Short videos

- One clear message or interesting moment.
    
- Complete sentences and understandable context.
    
- Under 1 minute.
    
- Natural beginning and ending.
    
- No unnecessary livestream interactions.
    
- Each clip makes sense independently.
    

### Tool-related videos

- Tool name is clear.
    
- Short explanation of what it does.
    
- Multiple tools organized logically.
    
- Under 1 minute.
    

## 9. Main Editing Principle

Watch carefully, understand the context, organize related topics, and turn the livestream into clean videos that people can watch independently.

The goal is not simply to cut the livestream into smaller pieces. It is to turn the creator's conversations into organized, valuable content without losing his original meaning or personality.

---

## 10. Future Observations & Updates

**This section is intentionally open.**

As I review more livestreams, I'll keep adding new observations about:

- the creator's speaking habits.
    
- Common topics and recurring discussions.
    
- Editing patterns that work well.
    
- Things that should be removed or preserved.
    
- Content formats that perform well.
    
- Improvements to the editing and publishing workflow.
    

**Last updated:** October 30, 2026

**Status:** Working document, not final.

## Output format (JSON only, no markdown fence)

{
  "clips": {
    "Clip name": {
      "title": "Shorts only: catchy TikTok-style title, max 8 words",
      "why": "one line: why this is a good clip",
      "needs_call": ["anything borderline you want the editor to decide"],
      "segments": [["start phrase, 4-8 words copied exactly from the transcript", 728, "end phrase copied exactly", 765],
                   ["start of a second piece of the same clip", 910, "end of that piece", 931]]
    }
  },
  "skipped": [{"what": "topic or time range", "reason": "why"}]
}
