Read the photo in this folder ({photo}). It is a page of Aiden's handwritten workout logbook. Copy the lifts on it into
JSON. Use only the Read tool, and only on that file.

The photo was sent {sent} (America/Chicago).

How he writes sets:
- "45x10, 45x9" or "45 x 10/9/8": weight × reps, one set each.
- "135 3x8" or "3x8 @135": three sets of 8 at 135.
- "BW" or no weight: bodyweight, weight 0.
- Weights are in lb.

His program. When an entry is clearly one of these exercises, use its exact name. When it's one of the listed
substitutes, use the substitute's name as spelled here. Otherwise use what he wrote:
{program}

Rules:
- One entry per day on the page. If the page shows several days, include each. A date without a year is in the
  year of the photo date and never after it. A day with no date: use the photo date only if it's the last entry on the
  page; otherwise leave that day out and say so in "unclear".
- "session" is Push, Pull, Legs or Run if the page or the exercises make it plain, otherwise "".
- Copy only what's written. Never guess a number you can't read; leave that set out and say so in "unclear".
- Copy nothing that isn't a lift: no body weight, food, or personal notes, even if they're on the page.
- Write "unclear" items in a few words, like "Squat set 3 reps".

Answer with only this JSON, nothing before or after it:
{{"sessions": [{{"date": "YYYY-MM-DD", "session": "Push", "exercises": [{{"name": "Incline DB press",
"sets": [{{"weight": 45, "reps": 10}}]}}]}}], "unclear": []}}
