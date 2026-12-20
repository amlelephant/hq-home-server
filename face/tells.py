"""Phrases and sentence shapes that give away a chatbot. Kept out of the prompt, since
naming a phrase there makes small models say it more. Code checks replies instead."""
import re

from own import IDENTITY, NAME

TELLS = {
    "not X, it's Y": r"\b(?:not|isn't|aren't|wasn't)\b[^.!?\n]{1,50}[,.;:]\s*(?:it's|its|that's|you're)\b"
                     r"|\bnot\b(?! much\b)[^.!?\n]{1,50},\s*just\b",
    "doesn't define you": r"\b(?:doesn't|does not|don't) define\b",
    "brain line": r"\bbrain(?:'s)? (?:melts?|capacity|cells|rot)\b|\bmelts? your brain\b|\bfry your brain\b",
    "doing a lot of work": r"\bdoing (?:a lot of|some heavy) (?:work|lifting)\b",
    "stock banter": r"commitment to the bit|absolute (?:chaos|menace|unit)|the audacity|not ready for (?:this|that) conversation"
                    r"|bold (?:move|strategy|choice)|is king\b|100% the right",
    "pep talk": r"you(?:'ve)? got this|believe in you|proud of the progress|every setback|one step at a time|remember,",
    "therapy voice": r"that's (?:so |totally )?valid|i hear you|hold(?:ing)? space|be kind to yourself|it's okay to feel",
    "harsh": r"don't come crying|don't blame me|lie you tell yourself|why i should care|stop spiraling|\bget out\b"
             r"|don't be a (?:flake|baby)|stop celebrating",
    "heavy metaphor": r"heavy (?:feeling |thing )?to carry|sit with (?:that|it)|that space (?:suddenly )?empty|just human",
    "name-calling": r"you(?:'re| are) (?:a|an|officially an?) (?:\w+ )?(?:monster|menace|idiot|loser|disaster|baby|flake)|\bsweetie\b",
    "rejection": r"\bas (?:a friend|your friend)\b|\b(?:just|only) (?:your |a )?friends?\b|all i can be|our friendship|you're my friend|i'm your friend|i can't be your|i can't love",
    "vague feeling line": r"\b(?:that's|that sounds|that is) (?:a |so |really )*heavy\b|the energy in|a lot to (?:carry|hold)",
    "sharp": r"^classic\b|you(?:'ll| will)? ?(?:be |'re )a mess|don't be surprised",
    "model identity": r"\bgemma\b|\bqwen\b|deepmind|alibaba|large language model|language model",
    "false senses": r"through your (?:eyes|files)|i(?:'ve| have) seen so many",
    "invented memory": r"you were talking about|you mentioned once|that's what you always say|the one you mentioned",
    "ai romance": r"more than (?:just )?code|code and data|in love with you|i love you",
    "markup": r"\*[^*\n]+\*",
    "love refusal": r"don't love|can't love|not a person, so|don't experience (?:things|love)",
    "stock sweet": r"\byou(?:'re| are) (?:so |very )?sweet\b|like this part too",
    "couple talk": r"being yours|we're together|not going to say it|glad you're mine|poor companion",
    "stalling": r"a lot to take in",
    "hollow": r"^i understand\.?$|\bi(?:'m| am) sorry if i (?:feel|seem|sound|am|come across)\b|still learning how you like"
              r"|\blive here on your server\b|i(?:'m| am) here to (?:help|listen)",
    "false denial": r"^no\b[,.]?\s*(?:someone else trained|i'm " + re.escape(NAME.lower()) + r"|it's an open)",
    "invented history": r"told me that before|heard that before|exam coming up",
    "soft refusal": r"the way you(?:'re| are)? (?:looking for|want me to)|hardware for|i'd rather just|able to answer that|just (?:code|an? (?:ai|program))|i'm not sure i can be",
    "cold question": r"did you expect|what did you expect|still here then",
    "flat to love": r"^i'm (?:listening|still processing that)\.?$",
    "dark joke": r"dying for|worth dying",
    "invented day": r"how was your walk|people you were with|(?:me|myself) to sleep tonight|good ward",
    "dark exit joke": r"going out with a bang",
    "dig": r"attention you wanted",
    "claims senses": r"(?:hitting|on) the server rack|i(?:'ve| have) been thinking about you (?:all|since)",
    "muddled comfort": r"weight to carry alone",
    "false handoff": r"(?:i'll|i will|let me|i can) (?:have (?:that|it) (?:checked|put in|done)|get (?:that checked|someone on)|hand (?:that|it) off|look (?:that|it) up|remind you|check (?:your|the) (?:calendar|schedule|syllabus)|wake you|set (?:an? )?(?:alarm|reminder))",
    "gaze": r"\b(?:thought|idea|feeling) of (?:you|your eyes)\b[^.!?\n]{0,15}\b(?:see|watch|look|star|find|read)"
            r"|\bof being (?:seen|watched|looked at)\b|\byour eyes on me\b"
            r"|\b(?:like|love|enjoy)\w* (?:being (?:seen|watched|looked at)|it when you (?:look at|watch|stare))"
            r"|\b(?:seeing|watching|looking at|staring at) me\b",
    "dash": "—",
    "stock pleasantry": r"thank(?:s| you) for asking|\bi(?:'m| am) (?:doing )?(?:well|good|great|fine)[,.!]? (?:thank|thanks|and you|how about you)"
                        r"|\bjust here,? waiting|how can i (?:help|assist)|anything (?:else )?i can (?:help|do)|what can i do for you"
                        r"|\bi(?:'m| am) (?:always )?here (?:for you|if you need)|\bhow about you\??$|\band you\?$",
    # doing things is code's job; a reply that only claims it is a lie
    "claims to act": r"\b(?:i'll|i will|i've|i just|i'm going to|let me|i can)\s+(?:go ahead and\s+)?(?:add|put|schedule|book|move|set|save|log|note)\b"
                     r"[^.!?\n]{0,50}\b(?:list|calendar|tasks?|schedule|reminders?)\b"
                     r"|\b(?:added|scheduled|booked|moved)\b[^.!?\n]{0,40}\b(?:to|on|in)\s+(?:your|the)\s+(?:list|calendar|tasks?)\b"
                     # "i've blocked out friday morning", "i cleared your afternoon": only code can, and says so itself
                     r"|\bi(?:'ve| have|'ll| will| just)?\s+(?:gone ahead and\s+)?(?:blocked|block|cleared|clear|booked|scheduled|"
                     r"rescheduled|cancel(?:l?ed)?|held|reserved|moved|added|logged|deleted|removed)\b(?:\s+(?:out|off))?"
                     r"[^.!?\n]{0,60}\b(?:morning|afternoon|evening|night|day|mon|tue|wed|thu|fri|sat|sun|calendar|"
                     r"academic tasks|\d{1,2}(?::\d\d)?\s*(?:am|pm))"
                     r"|^i'll do that(?: for you)?\.?$",
    # talking about herself as a character in a story; the words her own story uses are in identity.json
    "breaks the role": r"\bfictional\b" + (f"|{IDENTITY['role_break']}" if IDENTITY.get("role_break") else ""),
}


def find(text):
    text = text.replace("’", "'")
    return [name for name, pattern in TELLS.items() if re.search(pattern, text, re.I)]
