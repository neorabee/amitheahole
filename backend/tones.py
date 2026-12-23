"""
tones.py - rich, context-aware tone representation for chat messages.

The old classifier produced one canonical tone per message from flags
(hostile / manipulative / dismissive / ...). This module models tone as a
small network instead:

  * a taxonomy of ~30 rich tone nodes (affectionate, playful, vulnerable,
    hurt, exasperated, sarcastic, condescending, gaslighting, controlling,
    threatening, ...), each mapped to a backward-compatible canonical tone;
  * a lexicon of Gen Z / internet slang, emoji and pragmatic markers layered
    on top of the Hugging Face model signals;
  * contextual adjustment using the previous turns (banter vs. hostility,
    attacks on vulnerability, stonewalling, repair attempts, sarcasm);
  * a graph of messages linked by tone relations (escalation, provocation,
    deescalation, repair_attempt, attack_on_vulnerability, ...), plus
    speaker tone profiles, escalation chains and repair arcs.

It is pure Python (no model loading) so it can be unit-tested directly.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


# --------------------------------------------------------------------------- taxonomy
# rich tone -> (canonical tone, cluster, valence)
TONE_META: Dict[str, Tuple[str, str, float]] = {
    # warm / positive
    "affectionate": ("positive", "warm", 0.8),
    "supportive": ("positive", "warm", 0.7),
    "grateful": ("positive", "warm", 0.8),
    "enthusiastic": ("positive", "warm", 0.7),
    "reassuring": ("positive", "warm", 0.6),
    "playful": ("playful", "warm", 0.6),
    "flirty": ("playful", "warm", 0.6),
    "teasing": ("playful", "warm", 0.3),
    "apologetic": ("neutral", "neutral", 0.3),
    "accountable": ("neutral", "neutral", 0.4),
    # neutral / reflective
    "neutral": ("neutral", "neutral", 0.0),
    "matter_of_fact": ("neutral", "neutral", 0.0),
    "vulnerable": ("neutral", "neutral", -0.2),
    "hurt": ("neutral", "neutral", -0.4),
    "anxious": ("neutral", "neutral", -0.25),
    "boundary": ("boundary", "neutral", 0.2),
    "assertive": ("boundary", "neutral", 0.25),
    # friction
    "frustrated": ("frustrated", "friction", -0.45),
    "annoyed": ("frustrated", "friction", -0.4),
    "defensive": ("frustrated", "friction", -0.3),
    "disappointed": ("frustrated", "friction", -0.35),
    "critical": ("critical", "friction", -0.5),
    "dismissive": ("dismissive", "friction", -0.55),
    "condescending": ("dismissive", "friction", -0.65),
    "sarcastic": ("dismissive", "friction", -0.45),
    "passive_aggressive": ("dismissive", "friction", -0.55),
    "stonewalling": ("dismissive", "friction", -0.5),
    "manipulative": ("manipulative", "friction", -0.7),
    "guilt_tripping": ("manipulative", "friction", -0.65),
    "gaslighting": ("manipulative", "friction", -0.8),
    "controlling": ("manipulative", "friction", -0.7),
    "pressuring": ("pressuring", "friction", -0.5),
    "hostile": ("hostile", "friction", -0.8),
    "contemptuous": ("hostile", "friction", -0.9),
    "threatening": ("hostile", "friction", -1.0),
}

# Human-facing info for the rich tone HUD ("game" tone indicator). The tone
# name is the label; the description says what the tone signals in general,
# while validation builds a per-message `why` from concrete evidence.
TONE_INFO: Dict[str, Dict[str, str]] = {
    "affectionate": {"icon": "💖", "description": "Warm fondness, love, or closeness toward the other person."},
    "supportive": {"icon": "🤝", "description": "Encouraging, caring, or on the other person's side."},
    "grateful": {"icon": "🙏", "description": "Appreciation or thanks for something the other person did."},
    "enthusiastic": {"icon": "🔥", "description": "High-energy excitement, hype, or celebration."},
    "reassuring": {"icon": "🫂", "description": "Calming the other person down and signaling safety or no hard feelings."},
    "playful": {"icon": "😂", "description": "Joking, banter, or lighthearted fun rather than real conflict."},
    "flirty": {"icon": "😘", "description": "Romantic or flirtatious attention."},
    "teasing": {"icon": "😜", "description": "Mocking or poking fun in a (usually) light or affectionate way."},
    "apologetic": {"icon": "🙇", "description": "An apology, remorse, or acknowledging a mistake."},
    "accountable": {"icon": "🛠️", "description": "Owning the impact and taking responsibility for fixing it."},
    "neutral": {"icon": "😐", "description": "Plain, everyday talk with no strong emotional charge."},
    "matter_of_fact": {"icon": "📝", "description": "Direct factual information or logistics."},
    "vulnerable": {"icon": "🥺", "description": "Sharing fear, sadness, insecurity, or a soft emotional need."},
    "hurt": {"icon": "💔", "description": "Pain caused by something the other person said or did."},
    "anxious": {"icon": "😰", "description": "Worry, fear, nervousness, or anticipating the worst."},
    "boundary": {"icon": "🚧", "description": "Setting a limit, asking for space, or declining mistreatment."},
    "assertive": {"icon": "🗣️", "description": "Direct, confident self-expression without attacking the other person."},
    "frustrated": {"icon": "😤", "description": "Irritation or exasperation with the situation or the other person."},
    "annoyed": {"icon": "😒", "description": "Mild-to-moderate irritation or impatience."},
    "defensive": {"icon": "🛡️", "description": "Guarding oneself against blame or criticism, often reflexively."},
    "disappointed": {"icon": "😞", "description": "Let down because expectations or hopes were not met."},
    "critical": {"icon": "🔍", "description": "Evaluating or criticizing the other person's character or behavior."},
    "dismissive": {"icon": "🙄", "description": "Brushing off the other person's feelings or message as unimportant."},
    "condescending": {"icon": "👎", "description": "Talking down to the other person as if they are lesser or overreacting."},
    "sarcastic": {"icon": "🙃", "description": "Saying the opposite of the literal meaning to jab or mock."},
    "passive_aggressive": {"icon": "🫠", "description": "Indirect hostility, sighing, or pointed 'fine' / 'whatever' energy."},
    "stonewalling": {"icon": "🧱", "description": "Shutting down or giving a minimal reply to block an emotional conversation."},
    "manipulative": {"icon": "🎭", "description": "Trying to control the other person's feelings or choices through guilt or pressure."},
    "guilt_tripping": {"icon": "🪝", "description": "Using guilt, obligation, or 'after all I did' to steer the other person."},
    "gaslighting": {"icon": "🌀", "description": "Telling the other person their memory, perception, or feelings are not real."},
    "controlling": {"icon": "⛓️", "description": "Demanding access, obedience, or control over the other person's life."},
    "pressuring": {"icon": "⏳", "description": "Pushing for an immediate reply, decision, or action without respecting space."},
    "hostile": {"icon": "😡", "description": "Open anger or aggression aimed at the other person."},
    "contemptuous": {"icon": "🤬", "description": "Disdain or disgust that treats the other person as beneath respect."},
    "threatening": {"icon": "⚠️", "description": "A threat to harm, expose, punish, or sabotage the other person."},
}

RICH_TONES = list(TONE_META)
FRICTION_TONES = {t for t, (_, cluster, _) in TONE_META.items() if cluster == "friction"}
WARM_TONES = {t for t, (_, cluster, _) in TONE_META.items() if cluster == "warm"}
NEUTRAL_TONES = {t for t, (_, cluster, _) in TONE_META.items() if cluster == "neutral"}
SOFT_EMOTIONAL_TONES = {"vulnerable", "hurt", "anxious", "disappointed"}


# --------------------------------------------------------------------------- lexicon helpers
def _rx(patterns: Sequence[Tuple[str, float]]) -> List[Tuple[re.Pattern, float]]:
    return [(re.compile(p, re.I), w) for p, w in patterns]


LEXICON: Dict[str, List[Tuple[re.Pattern, float]]] = {
    "playful": _rx([
        (r"\b(?:lol|lmao|lmfao|rofl|haha+|hehe+|heh|jk|just kidding|kidding|smh|bruh moment|im dead|i'm dead|dying|lmaooo+|pls+|plz)\b", 0.5),
        (r"\b(?:fr fr|ong|no cap|bet|say less|lowkey|highkey|deadass|periodt|slay|ate|goated|goat|valid|based|wholesome|vibing|vibe check|not me|i can'?t even)\b", 0.3),
        (r"\b(?:you(?:'re|\s+are|\s+ur)?\s+(?:such\s+)?(?:a\s+)?(?:nerd|goof|dork|dummy|silly|drama queen|babygirl|baby boy|clown|bozo|freak|weirdo))\b", 0.35),
        (r"\b(?:stoppp+|brooo+|bruhh+|dudeee+|girl+\s+please|chile)\b", 0.35),
        (r"\b(?:chill|vibe|vibes)\b", 0.18),
    ]),
    "teasing": _rx([
        (r"\b(?:shut\s+up|stfu|cry about it|skill issue|get rekt|ratio(?:ed)?|L\s*\+?\s*ratio|im dead|i'?m dead|you wish|in your dreams)\b", 0.35),
        (r"\b(?:clown(?:ery)?|bozo|nerd|dork|goof|dummy|simp|pick me|npc)\b", 0.25),
    ]),
    "flirty": _rx([
        (r"\b(?:flirt(?:ing)?|cutie|pretty (?:girl|boy|thing)|handsome|cute|hot|date night|kiss(?:es)?|crush|my love|babe|baby|girlfriend|boyfriend|wifey|hubby|mouth watering|outyearn)\b", 0.4),
        (r"\b(?:you look (?:amazing|great|hot|good|cute)|i like you|i love you|love you|ily|ilyy)\b", 0.45),
    ]),
    "affectionate": _rx([
        (r"\b(?:love\s+(?:u|ya|you)|miss\s+(?:u|ya|you)|adore\s+you|care\s+about\s+you|sweetheart|honey|babe|baby|my (?:boy|guy|man|girl|person|favorite)|thankful for you|grateful for you|appreciate you|appreciate ya)\b", 0.5),
        (r"\b(?:xoxo|muah|kisses|hugs|sending hugs|sending love|thinking of you)\b", 0.45),
        (r"\b(?:happy (?:b-?day|birthday)|congrats|congratulations|so proud of you|proud of you)\b", 0.4),
    ]),
    "supportive": _rx([
        (r"\b(?:i'?m here for you|here for you|you got this|you'?ve got this|rooting for you|i believe in you|take your time|no rush|no worries|it'?s okay|it'?s fine|i understand|that makes sense|i hear you|you deserve|you matter|feel better|get well|i'?m sorry to hear|that sucks|talk to me|i'?m here|ill be there|i'll be there|im here)\b", 0.45),
        (r"\b(?:you'?re (?:so |really )?(?:thoughtful|kind|sweet|amazing|awesome|there for me|helpful|supportive)|good for you|happy to help)\b", 0.45),
    ]),
    "grateful": _rx([
        (r"\b(?:thank(?:s| you| u)|thx|ty|tysm|appreciate (?:it|you|ya|that)|grateful|thankful|means a lot|you'?re the best|i appreciate)\b", 0.55),
    ]),
    "reassuring": _rx([
        (r"\b(?:no worries|don'?t worry|it'?s okay|it'?s fine|we'?re good|we are good|all good|no problem|take your time|i promise|promise it'?s fine|it'?s not your fault|you'?re okay|it'?s alright|i'?m not mad|not upset|it'?s fine and we can)\b", 0.45),
    ]),
    "apologetic": _rx([
        (r"\b(?:i'?m sorry|im sorry|i am sorry|so sorry|apologiz(?:e|ing)|apologis(?:e|ing)|my bad|my fault|i was wrong|i messed up|that'?s on me|i shouldn'?t have|you'?re right|u right|fair enough|i take it back|i owe you an apology)\b", 0.55),
        (r"\b(?:i'?m|i\s+am|i\s+was)\s+(?:such\s+)?(?:an?\s+|the\s+)?(?:\w+\s+)?(?:asshole|idiot|jerk|dick|moron|loser|fool)\b", 0.5),
        (r"\b(?:i\s+)?(?:fucked?|screwed)\s+(?:that|this|it)\s+up\b|"
         r"\bshould'?ve\s+(?:responded|replied|texted|called|been\s+there|listened|told\s+you|come|done\s+(?:that|better))\b", 0.5),
        (r"\bsorry\b", 0.25),
    ]),
    "accountable": _rx([
        (r"\b(?:i was wrong|i messed up|my fault|my bad|that'?s on me|i shouldn'?t have|you'?re right|u right|i hear you|fair enough|i take it back|i need to work on|i'?ll do better|i will do better|i own that|that was on me)\b", 0.55),
        (r"\b(?:i'?m|i\s+am|i\s+was)\s+(?:such\s+)?(?:an?\s+|the\s+)?(?:\w+\s+)?(?:asshole|idiot|jerk|dick|moron|loser|fool)\b|"
         r"\b(?:i\s+)?(?:fucked?|screwed)\s+(?:that|this|it)\s+up\b", 0.5),
    ]),
    "vulnerable": _rx([
        (r"\b(?:i'?m hurt|i am hurt|i feel (?:sad|lonely|awful|terrible|like crap|unwanted|insecure|anxious|scared|afraid|hurt|small|stupid)|i'?m (?:sad|lonely|scared|afraid|anxious|depressed|exhausted|tired|hurt|struggling|overwhelmed)|i just wanted|i was trying|i'?m trying|i am trying|i can'?t do this anymore|i don'?t feel (?:good|great|okay|ok)|i need (?:some )?space|i need a minute|i miss you|i miss u|not good enough|i'?m not okay|i'?m not ok|i wanted to talk|i just feel|feel like i'?m|please don'?t|i'?m begging|all i'?m asking|i just want|why won'?t you)\b", 0.45),
        (r"\b(?:i'?m (?:nothing|a burden|too much|not enough|worthless|stupid|dumb|an idiot|such a mess)|nobody cares|no one cares|i hate myself|i give up|i'?m tired of|i can'?t lie)\b", 0.45),
    ]),
    "hurt": _rx([
        (r"\b(?:that hurt(?:s)?|this is hurtful|it'?s hurtful|you hurt me|that'?s hurtful|hurtful|makes? me feel (?:sad|bad|unwanted|unloved|lonely)|really hurt|i'?m really hurt|kind of hurt|this is kinda hurtful|it hurt(?:s)? me)\b", 0.6),
        (r"\b(?:you'?re hurting me|i feel hurt|why would you say that|after everything i'?ve done for you)\b", 0.35),
    ]),
    "anxious": _rx([
        (r"\b(?:i'?m scared|i'?m afraid|i'?m worried|i'?m anxious|i'?m nervous|panic(?:king)?|i can'?t stop thinking|what if you|please don'?t leave|are you mad at me|do you hate me|i'?m overthinking)\b", 0.45),
    ]),
    "boundary": _rx([
        (r"\b(?:please don'?t (?:talk|speak|yell|text|message|do that)|don'?t (?:talk|speak) to me like that|not okay with|not comfortable|i'?m not comfortable|i need(?:ed)? (?:some )?space|need some space|take some space|leave me alone|stop (?:yelling|shouting|texting|messaging|contacting|tracking|monitoring) (?:at )?me|let'?s talk (?:about this )?(?:tomorrow|later)|i need a (?:minute|moment|break)|different ideas of respect|setting a boundary|that'?s a boundary|i said no|no means no|please respect|i'?m not doing this|don'?t (?:call|text|message) me|stop it|i'?m done talking|we can talk when|i need you to stop|do not contact me|step back|that'?s not okay|that'?s unacceptable|i'?m not comfortable being)\b", 0.6),
        (r"\b(?:my boundary|boundaries|respect my|i won'?t be spoken to|i don'?t want to be (?:yelled at|tracked|controlled))\b", 0.5),
    ]),
    "assertive": _rx([
        (r"\b(?:i told you|i said|i'?m not going to|i won'?t|we need to talk|i need an answer|i expect|i'?m asking you|let'?s be clear|i'?m serious)\b", 0.25),
    ]),
    "frustrated": _rx([
        (r"\b(?:i'?m done|so done|sick of|tired of|fed up|over it|can'?t take|come on|unbelievable|ridiculous|absurd|annoying|exhausting|i can'?t believe|what the hell|this is crazy)\b", 0.4),
        (r"\b(?:ugh+|smh|bruh\s+chill|bro\s+chill|chill|calm down|seriously\??|are you serious|for real\??|give me a break|why would you)\b", 0.25),
    ]),
    "annoyed": _rx([
        (r"\b(?:stop it|stop that|not again|again\??|don'?t start|whatever man|here we go|why do you do this|you'?re doing too much|you are doing too much|that'?s annoying|how annoying|leave it)\b", 0.3),
        (r"\b(?:dry as hell|so dry|cringe|corny|ugh)\b", 0.3),
        (r"\b(?:chill|bro chill)\b", 0.2),
    ]),
    "defensive": _rx([
        (r"\b(?:i didn'?t|i never|it wasn'?t me|that'?s not what happened|you'?re the one|you started it|i was just|i'?m not the one|why are you blaming|don'?t blame me|i thought we|i was running late|i said i was sorry)\b", 0.35),
    ]),
    "critical": _rx([
        (r"\b(?:you(?:'re|\s+are|\s+ur)?\s+(?:just\s+)?(?:always|never)|you\s+always|you\s+never|all\s+the\s+time|you(?:'re|\s+are|\s+ur)?\s+(?:also\s+|just\s+|really\s+|honestly\s+|literally\s+|actually\s+)*so\s+(?:depressed|sensitive|dramatic|insecure|needy|emotional|pathetic|lazy|selfish|annoying|exhausting|toxic|negative|clingy|crazy|insane|useless|worthless|stupid|dumb|dense|delusional)|why are you (?:always|so)|stop being so|grow up|act your age|toughen up|you need to (?:change|be less|stop)|you'?re too much|you are too much|you'?re a lot|you are a lot)\b", 0.55),
        (r"\b(?:that'?s not how relationships work|you'?re not a child|stop acting like a child|you'?re not a baby|you'?re such a burden|you'?re the problem)\b", 0.45),
    ]),
    "dismissive": _rx([
        (r"\b(?:whatever|idc|idgaf|i don'?t care|don'?t care|not my problem|deal with it|that'?s nice|cool story|not that deep|it'?s not that deep|blowing this (?:way )?out of proportion|overreacting|too sensitive|you'?re dramatic|stop being dramatic|talk to your therapist|get over it|move on|that'?s your problem|womp womp|cry about it|good for you|bless your heart|sure jan|cool beans|neat|we all get hurt|everyone gets hurt|that'?s life|lots of people have it worse|get a grip|seek help|you need help)\b", 0.45),
        (r"^\s*(?:k+|ok(?:ay)?|sure|fine|cool|whatev(?:er)?|meh|lol)\.?\s*$", 0.35),
        (r"\b(?:don'?t make excuses|shut up|stfu|grow up|who asked|nobody asked|get lost|go away|kick rocks)\b", 0.45),
    ]),
    "condescending": _rx([
        (r"\b(?:womp womp|bless your heart|sure jan|ok buddy|ok boomer|you'?re delusional|you'?re crazy|you'?re hysterical|you'?re too (?:sensitive|emotional|dramatic)|act your age|immature|childish|whining like a child|like a child|patronizing|condescending|you wouldn'?t understand|adult conversation|talk like an adult|wouldn'?t understand|that'?s cute|how cute|be serious|do you hear yourself)\b", 0.55),
    ]),
    "sarcastic": _rx([
        (r"(?:/s\b|\b(?:oh great|oh wonderful|nice going|thanks a lot|thanks for nothing|love that for (?:me|you)|so glad|yeah right|sure thing|as if|what a surprise|who would'?ve thought|big surprise|cool cool cool|okay then|good luck with that|have fun with that|must be nice|whatever you say|if you say so|great\.|awesome\.)\b)", 0.5),
    ]),
    "passive_aggressive": _rx([
        (r"\b(?:fine\.?\s*$|whatever\.?\s*$|if that'?s what you think|i guess i'?m the bad guy|i guess i'?m just|i'?m used to it|it'?s fine\.|no it'?s fine|don'?t worry about me|i'?ll just|nobody ever|i guess not|guess i'?ll just|do whatever you want|you do you|good for you|not like you care|as usual|of course you did|must be nice)\b", 0.5),
    ]),
    "manipulative": _rx([
        (r"\b(?:after (?:all )?i(?:'ve| have)? done|if you (?:really |actually )?(?:loved|cared)|if you cared|you'?re making me|look what you made me do|don'?t make me|i guess i'?m just (?:the worst|a bad|selfish|terrible)|i'?m such a bad|you owe me|you'?re lucky (?:i|that)|i do everything for you|nobody (?:loves|cares about|understands) me|everyone (?:agrees|thinks|says)|you'?re the only one|you'?re the reason|it'?s your fault|you made me do|if it (?:wasn'?t|weren'?t) for you|you should feel (?:bad|guilty|ashamed)|shame on you|how could you do this to me|i can'?t believe you would do this to me|after everything|you'?re forcing me|you left me no choice)\b", 0.55),
        (r"\b(?:i'?ll hurt myself|i'?ll kill myself|you'?ll be sorry if|don'?t leave me or|i can'?t live without you)\b", 0.55),
    ]),
    "guilt_tripping": _rx([
        (r"\b(?:after (?:all )?i(?:'ve| have)? done|if you (?:really |actually )?(?:loved|cared)|if you cared|i guess i'?m the bad guy|i guess i'?m just|you should feel (?:bad|guilty|ashamed)|shame on you|you owe me|how could you do this to me|i do everything for you|you'?re so ungrateful|i sacrifice(?:d)? everything|no one appreciates me|you'?re making me feel|you made me feel)\b", 0.55),
    ]),
    "gaslighting": _rx([
        (r"\b(?:you'?re imagining|you are imagining|you imagined|imagining things|that never happened|i never said|i didn'?t say that|you made that up|you'?re making (?:that|it|things) up|you'?re remembering (?:it )?wrong|you misremember|you'?re delusional|you'?re crazy|you'?re insane|you'?re paranoid|you'?re overreacting|you'?re too sensitive|you'?re being dramatic|stop being dramatic|it'?s all in your head|you'?re wrong about|you don'?t remember|you keep imagining|stop exaggerating|you'?re exaggerating|you'?re being crazy|calm down you'?re)\b", 0.6),
    ]),
    "controlling": _rx([
        (r"\b(?:send me (?:your )?(?:live )?location|share (?:me )?your (?:live )?location|send (?:me )?(?:your|ur) (?:photo|pic|picture|screenshot)|send (?:me )?a (?:photo|pic|picture|screenshot)(?: right now| now)|take a (?:photo|pic|screenshot)|show me your (?:phone|messages|texts|dms|location)|give me your (?:password|phone|passcode|login)|delete (?:all )?your (?:friends|contacts|photos|social)|block (?:him|her|them|that person)|unfollow|you'?re not (?:allowed|going|wearing|talking)|i don'?t want you (?:talking|going|hanging|seeing)|you need to ask|check in with me|where are you right now|who are you with right now|what are you wearing|don'?t wear that|turn on (?:your )?location|track(?:ing|ed)?|report back|keep me updated or|if you don'?t (?:answer|reply|send|show)|you'?re mine|you belong to me)\b", 0.5),
    ]),
    "pressuring": _rx([
        (r"\b(?:answer me|reply(?: now)?|pick up(?: the phone)?|respond(?: now)?|why aren'?t you answering|are you ignoring me|don'?t ignore me|i know you'?re (?:there|online|awake)|you can'?t ignore me|call me back(?: now)?|call me|text me back|i need to know|right now|immediately|don'?t make me wait|i'?m waiting|send the photo right now|stop playing the victim)\b", 0.4),
    ]),
    "hostile": _rx([
        (r"\b(?:shut up|shut the (?:hell|fuck) up|fuck off|fuck you|fuck u|screw you|screw off|go to hell|piss off|drop dead|i hate you|you'?re (?:such )?(?:an? )?(?:idiot|moron|imbecile|loser|failure|pathetic|disgusting|trash|garbage|waste of space|joke|clown|bozo|bum|freak|weirdo|creep|cringe|mid|worthless|useless|stupid|dumb|dense|ignorant|nasty|toxic|evil|selfish|manipulative|insane|crazy|delusional|embarrassing|a mess|a joke|a loser|a failure)|nobody (?:asked|cares)|who asked|you'?re cooked|you are cooked|you'?re done|you'?re dead|you'?re so cooked|touch grass|stay mad|seethe|cope harder|cry about it|get a life|ratio(?:ed)?|L take|take the L|brainrot|npc|pick me|simp|glazing|glazer|meatrider|dickrider|you suck|that'?s the dumbest|worst take|so mid|you sound (?:dumb|stupid|pathetic)|no one cares|you'?re the problem|you'?re hopeless|you'?re a disappointment|i'?m done with you|i'?m leaving you|we'?re over|i'?ll (?:expose|post|tell everyone|ruin)|you'?ll regret|watch what happens|i'?ll make you|or else|you'?ll be sorry|you better watch out|you are pathetic|ur (?:such )?(?:an? )?(?:idiot|loser|pathetic|cringe|clown))\b", 0.55),
        (r"\b(?:you(?:'re|\s+are|\s+ur)?\s+(?:so\s+|such\s+)?(?:fucking|fuckin|freaking)?\s*(?:needy|stupid|annoying|exhausting|pathetic|useless|worthless|dramatic|sensitive|crazy|insane|toxic|a joke|cooked))\b", 0.55),
        (r"\b(?:you\s+(?:always|never)\s+(?:do|make|say|need|want|ruin|start|complain).*)\b", 0.3),
    ]),
    "contemptuous": _rx([
        (r"\b(?:pathetic|disgusting|waste of space|trash|garbage|scum|vermin|parasite|moron|imbecile|filth|you'?re a joke|you are a joke|you'?re such a joke|you'?re beneath me|i look down on you|grow up.*whining|whining like a child|crybaby|stop crying|nobody likes you|no one likes you|everyone hates you|you'?re embarrassing|how embarrassing|so embarrassing|get a life|touch grass|you'?re a loser|you are a loser|you'?re so mid|you are so mid|L take|ratio|clown(?:ery)?|bozo|you'?re cooked|you are cooked)\b", 0.55),
        (r"\b(?:cope|seethe|stay mad|mad bro|cry about it|skill issue|l + ratio|you'?re a walking red flag|walking red flag)\b", 0.45),
    ]),
    "threatening": _rx([
        (r"\b(?:kys|kill yourself|go die|hope you die|i'?ll kill|i'?ll hurt you|i'?ll find you|i'?ll expose you|i'?ll post (?:this|your|our)|i'?ll tell everyone|you'?ll pay|you'?ll regret this|watch your back|watch what happens|or else|i'?ll ruin you|i will destroy you|i'?ll end you|you'?re dead|i'?ll make you sorry|i'?ll get you)\b", 0.75),
    ]),
    "neutral": _rx([
        (r"\b(?:ok(?:ay)?|yeah|yes|no|sure|thanks|hello|hey|hi|what'?s up|how are you|i'?m at|on my way|be there|see you|sounds good|let me know|when will|where are you|did you|are you|can you|could you|would you)\b", 0.12),
    ]),
}


# --------------------------------------------------------------------------- emoji
# Base emoji weights; contextual rules disambiguate 😭 / 💀 / 🔥 / 🥺 etc.
EMOJI_SCORES: Dict[str, Dict[str, float]] = {
    "😂": {"playful": 0.7}, "🤣": {"playful": 0.7}, "😆": {"playful": 0.55},
    "😅": {"playful": 0.45, "anxious": 0.2}, "😜": {"playful": 0.55, "flirty": 0.2},
    "😝": {"playful": 0.55}, "🤪": {"playful": 0.5}, "🤭": {"playful": 0.5},
    "😹": {"playful": 0.55}, "😸": {"playful": 0.5}, "😎": {"playful": 0.35},
    "🥳": {"enthusiastic": 0.55, "playful": 0.35}, "🎉": {"enthusiastic": 0.55},
    "🔥": {"enthusiastic": 0.35, "flirty": 0.25},
    "❤": {"affectionate": 0.65}, "♥": {"affectionate": 0.65}, "💕": {"affectionate": 0.65, "flirty": 0.25},
    "💖": {"affectionate": 0.65}, "💗": {"affectionate": 0.6}, "💘": {"affectionate": 0.55, "flirty": 0.3},
    "💝": {"affectionate": 0.55}, "🥰": {"affectionate": 0.65, "flirty": 0.25},
    "😍": {"affectionate": 0.55, "flirty": 0.3}, "😘": {"affectionate": 0.5, "flirty": 0.45},
    "😊": {"affectionate": 0.35, "supportive": 0.25}, "😇": {"supportive": 0.3},
    "🤗": {"supportive": 0.45, "affectionate": 0.4}, "🫶": {"affectionate": 0.55, "supportive": 0.35},
    "🫂": {"supportive": 0.5}, "🙏": {"grateful": 0.45, "supportive": 0.3},
    "😘": {"affectionate": 0.5, "flirty": 0.45}, "😏": {"flirty": 0.25, "sarcastic": 0.25},
    "😉": {"playful": 0.4, "flirty": 0.4}, "✨": {"enthusiastic": 0.35},
    "💯": {"enthusiastic": 0.35, "supportive": 0.2}, "👏": {"supportive": 0.35, "enthusiastic": 0.25},
    "🥺": {"vulnerable": 0.45, "affectionate": 0.2}, "🥹": {"vulnerable": 0.35, "affectionate": 0.25},
    "😢": {"hurt": 0.5, "vulnerable": 0.3}, "😭": {"hurt": 0.25, "playful": 0.25, "vulnerable": 0.25},
    "💔": {"hurt": 0.55, "vulnerable": 0.35}, "😔": {"hurt": 0.4, "vulnerable": 0.25},
    "😞": {"hurt": 0.4, "vulnerable": 0.3}, "😥": {"hurt": 0.35, "anxious": 0.25},
    "😿": {"hurt": 0.4}, "😰": {"anxious": 0.45}, "😨": {"anxious": 0.45},
    "😱": {"anxious": 0.35, "enthusiastic": 0.2}, "😬": {"anxious": 0.35, "defensive": 0.15},
    "😤": {"annoyed": 0.45, "frustrated": 0.35}, "😠": {"frustrated": 0.5, "hostile": 0.2},
    "😡": {"frustrated": 0.55, "hostile": 0.35}, "🤬": {"hostile": 0.6, "contemptuous": 0.45},
    "😒": {"annoyed": 0.4, "dismissive": 0.35, "sarcastic": 0.2}, "😑": {"annoyed": 0.35, "dismissive": 0.3},
    "🙄": {"dismissive": 0.45, "condescending": 0.35, "frustrated": 0.25}, "😩": {"frustrated": 0.4},
    "😫": {"frustrated": 0.4}, "😮‍💨": {"frustrated": 0.35, "reassuring": 0.15},
    "🙃": {"sarcastic": 0.5, "passive_aggressive": 0.3}, "🤡": {"sarcastic": 0.45, "contemptuous": 0.35, "playful": 0.15},
    "💀": {"playful": 0.3, "contemptuous": 0.15}, "😐": {"dismissive": 0.35, "neutral": 0.2},
    "🤷": {"dismissive": 0.4, "annoyed": 0.2}, "🤷‍♂": {"dismissive": 0.4},
    "🤷‍♀": {"dismissive": 0.4}, "💅": {"dismissive": 0.35, "playful": 0.2},
    "🖕": {"hostile": 0.8, "contemptuous": 0.7},
    "🫠": {"defensive": 0.2, "frustrated": 0.2, "playful": 0.15},
    "😶": {"stonewalling": 0.3, "dismissive": 0.2},
}
# remove accidental duplicate keys harmless; build a clean map
_EMOJI_SKIP = {"\ufe0f", "\u200d"}


def _iter_emoji_chars(text: str) -> Iterable[str]:
    for ch in text:
        if ch in _EMOJI_SKIP or ch in "\u20e3":
            continue
        if ch in EMOJI_SCORES:
            yield ch


# Tone-word cues used for context rules.
LAUGHTER_RE = re.compile(r"\b(?:lol|lmao|lmfao|rofl|haha+|hehe+|jk|just kidding|kidding)\b|[\U0001F602\U0001F923\U0001F606\U0001F605]", re.I)
APOLOGY_RE = re.compile(r"\b(?:i'?m sorry|im sorry|i am sorry|so sorry|apologiz(?:e|ing)|apologis(?:e|ing)|my bad|my fault|i was wrong|i messed up|that'?s on me|i shouldn'?t have|you'?re right|u right|fair enough|i take it back)\b", re.I)
BARE_SORRY_RE = re.compile(r"^\s*(?:like\s+)?sorry\s*[.!]*\s*$", re.I)
TERSE_RE = re.compile(r"^\s*(?:k+|ok(?:ay)?|sure|fine|cool|whatev(?:er)?|meh|idc|whatever|hm+|mm+|right|yep|yeah)\.?\s*$", re.I)
QUESTION_RE = re.compile(r"\?\s*$")
PLAYFUL_CUE_RE = re.compile(r"\b(?:lol|lmao|lmfao|rofl|haha+|hehe+|jk|just kidding|kidding|bro|bruh|dude|bestie|fr|ong|bet|no cap|lowkey|highkey)\b|[\U0001F602\U0001F923\U0001F606\U0001F605\U0001F92D\U0001F61C\U0001F61D\U0001F92A]", re.I)
NEGATIVE_EMOJI_RE = re.compile("[\U0001F612\U0001F644\U0001F621\U0001F620\U0001F92C\U0001F595\U0001F480\U0001F921\U0001F61E\U0001F622\U0001F494]")
POSITIVE_WORDS_RE = re.compile(r"\b(?:great|wonderful|amazing|awesome|love|loved|glad|happy|nice|fun|best|cool|perfect|fantastic|excited|thrilled)\b", re.I)
PROVOCATION_RE = re.compile(r"\b(?:shut up|stfu|idiot|stupid|pathetic|loser|trash|garbage|worthless|useless|crazy|insane|delusional|needy|exhausting|disgusting|hate you|fuck off|fuck you|nobody asked|who asked|touch grass|cry about it|grow up|whining|clown)\b", re.I)
CONFRONTATION_JOKE_RE = re.compile(
    r"\b(?:read that again|tell me how|what'?s funny|explain(?:ing)? (?:the|that) joke|"
    r"are jokes|was(?:n'?t)? a joke|not funny|so funny)\b",
    re.I,
)
SUBMISSIVE_RE = re.compile(r"\b(?:i'?m sorry|maybe you'?re right|i guess|i'?m wrong|my bad|it'?s my fault|i didn'?t mean to|i don'?t know what i)\b", re.I)


# --------------------------------------------------------------------------- base scoring
def _clip(x: float) -> float:
    return max(0.0, min(1.0, float(x)))


def _merge(scores: Dict[str, float], label: str, value: float) -> None:
    if value > scores.get(label, 0.0):
        scores[label] = _clip(value)


def _add(scores: Dict[str, float], label: str, value: float) -> None:
    scores[label] = _clip(scores.get(label, 0.0) + value)


def _lexicon_scores(text: str) -> Dict[str, float]:
    scores: Dict[str, float] = defaultdict(float)
    if not text:
        return scores
    for label, patterns in LEXICON.items():
        total = 0.0
        for rx, weight in patterns:
            matches = rx.findall(text)
            if matches:
                # a repeated marker counts slightly more, capped
                total += weight * (1.0 + 0.25 * (min(len(matches), 3) - 1))
        if total:
            scores[label] += total
    for ch in _iter_emoji_chars(text):
        for label, weight in EMOJI_SCORES.get(ch, {}).items():
            scores[label] += weight
    return {k: _clip(v) for k, v in scores.items()}


def base_tone_scores(
    text: str,
    emo: Optional[Dict[str, float]] = None,
    tox: Optional[Dict[str, float]] = None,
    beh: Optional[Dict[str, float]] = None,
    flags: Optional[Sequence[str]] = None,
    soft_flags: Optional[Sequence[str]] = None,
    impolite: Optional[float] = None,
    is_playful: bool = False,
    is_positive: bool = False,
    is_boundary: bool = False,
) -> Dict[str, float]:
    """Combine model signals, flags, slang lexicon and emoji into rich tone scores."""
    emo = emo or {}
    tox = tox or {}
    beh = beh or {}
    flags = set(flags or [])
    soft_flags = set(soft_flags or [])
    s: Dict[str, float] = defaultdict(float)

    def e(k: str) -> float:
        return float(emo.get(k, 0.0) or 0.0)

    # ---- model-driven priors
    _merge(s, "affectionate", max(e("love"), e("caring") * 0.8, e("desire") * 0.6))
    _merge(s, "supportive", max(e("caring") * 0.85, e("approval") * 0.7, e("optimism") * 0.5))
    _merge(s, "grateful", e("gratitude"))
    _merge(s, "enthusiastic", max(e("excitement"), e("joy") * 0.85, e("pride") * 0.6))
    _merge(s, "playful", e("amusement") * 0.95)
    _merge(s, "flirty", e("desire") * 0.75)
    _merge(s, "vulnerable", max(e("sadness") * 0.9, e("embarrassment") * 0.5, e("nervousness") * 0.5))
    _merge(s, "hurt", max(e("sadness"), e("disappointment") * 0.8))
    _merge(s, "disappointed", e("disappointment"))
    _merge(s, "anxious", max(e("nervousness"), e("fear")) * 0.95)
    _merge(s, "frustrated", max(e("anger") * 0.72, e("annoyance") * 0.85, e("disapproval") * 0.55))
    _merge(s, "annoyed", e("annoyance"))
    _merge(s, "defensive", max(e("disapproval") * 0.5, e("anger") * 0.35))
    _merge(s, "critical", max(e("disapproval") * 0.72, e("anger") * 0.3))
    _merge(s, "dismissive", max(e("disapproval") * 0.5, e("disgust") * 0.35))
    _merge(s, "hostile", max(e("anger") * 0.75, e("disgust") * 0.55))
    _merge(s, "contemptuous", max(e("disgust") * 0.7, e("anger") * 0.45))
    _merge(s, "apologetic", e("remorse") * 0.9)
    _merge(s, "accountable", e("remorse") * 0.65)
    _merge(s, "neutral", e("neutral") * 0.85)
    _merge(s, "matter_of_fact", e("neutral") * 0.5)

    # Toxicity / NLI behavior scores are already thresholded (and corroborated)
    # into flags by the classifier; using their raw probabilities here caused
    # false "hostile"/"manipulative" reads on neutral text, so the flag block
    # below is the single source of truth for those models.

    # The politeness model (polite-guard) is only used by the flag pass as a
    # *corroborating* signal; its raw probability is noisy on casual phrasing
    # ("I miss you", "sorry") and must not by itself create a frustrated tone.

    # All-caps shouting with length is an expressive (often hostile) signal,
    # unless the turn is already clearly playful/positive/celebratory or there
    # is no negative affect / all_caps flag backing it (e.g. "MY BOIIII").
    letters = [c for c in text if c.isalpha()]
    neg_affect = max(
        float(emo.get(k, 0.0) or 0.0)
        for k in ("anger", "annoyance", "disgust", "disapproval")
    )
    shouting_flags = {
        "all_caps", "aggressive", "manipulation", "gaslighting",
        "unreasonable demand", "dismissive", "hostile",
    }
    if (
        len(letters) >= 8
        and sum(c.isupper() for c in letters) / len(letters) >= 0.7
        and not (is_playful or is_positive or is_boundary)
        and (neg_affect >= 0.35 or bool(flags & shouting_flags))
    ):
        _merge(s, "hostile", 0.52)
        _merge(s, "contemptuous", 0.42)
        _merge(s, "frustrated", 0.4)

    # ---- explicit flags add evidence
    if flags:
        if flags & {"toxic", "insult", "obscene", "severe_toxic"}:
            _merge(s, "hostile", 0.72)
            _merge(s, "contemptuous", 0.65)
        if flags & {"threat", "identity_hate"}:
            _merge(s, "threatening", 0.85)
            _merge(s, "hostile", 0.85)
        if "aggressive" in flags:
            _merge(s, "hostile", 0.82)
            _merge(s, "contemptuous", 0.6)
        if "all_caps" in flags:
            _merge(s, "hostile", 0.62)
            _merge(s, "contemptuous", 0.45)
        if "repeated_insults" in flags:
            _merge(s, "contemptuous", 0.7)
        if "manipulation" in flags:
            _merge(s, "manipulative", 0.78)
            _merge(s, "guilt_tripping", 0.65)
        if "gaslighting" in flags:
            _merge(s, "gaslighting", 0.85)
            _merge(s, "manipulative", 0.7)
        if "unreasonable demand" in flags:
            _merge(s, "controlling", 0.78)
            _merge(s, "pressuring", 0.72)
        if "dismissive" in flags:
            _merge(s, "dismissive", 0.78)
            _merge(s, "condescending", 0.5)
    if soft_flags:
        if "stonewalling" in soft_flags:
            _merge(s, "stonewalling", 0.72)
            _merge(s, "dismissive", 0.6)
        if "you_always_never" in soft_flags:
            _merge(s, "critical", 0.62)
        if "message_burst" in soft_flags:
            _merge(s, "pressuring", 0.45)

    # ---- explicit context booleans from classifier's rules
    if is_playful:
        _merge(s, "playful", 0.66)
    if is_positive:
        _merge(s, "supportive", 0.45)
        _merge(s, "reassuring", 0.35)
    if is_boundary:
        _merge(s, "boundary", 0.68)

    # ---- slang / emoji / pragmatic lexicon
    for label, val in _lexicon_scores(text).items():
        if label == "neutral":
            continue
        _add(s, label, val)

    # If nothing meaningful fired, let neutral carry the message when the
    # neutral emotion is strong; otherwise keep the priors but make sure
    # neutral is represented for calm text.
    friction = max((s.get(t, 0.0) for t in FRICTION_TONES), default=0.0)
    warm = max((s.get(t, 0.0) for t in WARM_TONES), default=0.0)
    emotional = max((s.get(t, 0.0) for t in SOFT_EMOTIONAL_TONES), default=0.0)
    if e("neutral") >= 0.6 and friction < 0.35 and warm < 0.35 and emotional < 0.35:
        _merge(s, "neutral", e("neutral"))
        _merge(s, "matter_of_fact", e("neutral") * 0.7)

    # Strip tiny noise values; cap.
    return {k: round(_clip(v), 4) for k, v in s.items() if v >= 0.05}


# --------------------------------------------------------------------------- context
def _top(scores: Dict[str, float], k: int = 3) -> List[Tuple[str, float]]:
    return sorted(((lbl, float(v)) for lbl, v in scores.items() if v > 0), key=lambda kv: kv[1], reverse=True)[:k]


def _dominant(scores: Dict[str, float], exclude: Iterable[str] = ()) -> Optional[str]:
    ex = set(exclude)
    for lbl, val in _top(scores, 12):
        if lbl not in ex and val >= 0.2:
            return lbl
    return None


def apply_context(
    scores: Dict[str, float],
    text: str,
    history: Sequence[dict],
    emo: Optional[Dict[str, float]] = None,
    speaker: Optional[str] = None,
) -> Tuple[Dict[str, float], List[str], Dict[str, Any]]:
    """Adjust a message's tone scores using earlier turns.

    `history` is the already-analysed messages (in order); each has at least
    speaker, text, tone, tones (dict) and flagged. Returns (scores, notes, info).
    """
    emo = emo or {}
    s = dict(scores)
    notes: List[str] = []
    info: Dict[str, Any] = {}
    if not history:
        return s, notes, info

    def add(label: str, amount: float) -> None:
        s[label] = _clip(s.get(label, 0.0) + amount)

    def damp(label: str, factor: float) -> None:
        if label in s:
            s[label] = _clip(s[label] * factor)

    prev_any = history[-1]
    # Most recent message from the other speaker relative to the current one.
    prev_other = prev_any
    if speaker is None:
        # Fall back to the last message from the opposite speaker of history[-1].
        if len(history) >= 2:
            for m in reversed(history[:-1]):
                if m.get("speaker") != prev_any.get("speaker"):
                    prev_other = m
                    break
    elif prev_any.get("speaker") == speaker:
        for m in reversed(history):
            if m.get("speaker") != speaker:
                prev_other = m
                break

    prev_any_tone = prev_any.get("tone", "neutral")
    prev_other_tone = prev_other.get("tone", "neutral")
    prev_other_tones = prev_other.get("tones", {}) or {}
    prev_any_tones = prev_any.get("tones", {}) or {}
    prev_other_text = (prev_other.get("text") or "").strip()
    prev_any_text = (prev_any.get("text") or "").strip()
    prev_other_flagged = bool(prev_other.get("flagged"))
    prev_any_flagged = bool(prev_any.get("flagged"))
    text_s = text.strip()

    # ---- emoji disambiguation
    # 😭 / 💀 mean laughing in casual/banter contexts, hurt/mockery in conflict.
    if "😭" in text_s:
        if LAUGHTER_RE.search(text_s) or _dominant(s, ["hurt", "vulnerable", "anxious"]) is None and max(s.get("hurt", 0), s.get("vulnerable", 0)) < 0.3:
            if s.get("hurt", 0) <= 0.4:
                add("playful", 0.25)
                damp("hurt", 0.5)
                damp("vulnerable", 0.5)
                notes.append("emoji_laugh_cry_playful")
        else:
            add("hurt", 0.25)
            damp("playful", 0.4)
    if "💀" in text_s:
        if LAUGHTER_RE.search(text_s) and not prev_other_flagged:
            add("playful", 0.3)
            damp("contemptuous", 0.5)
            notes.append("emoji_skull_banter")
        elif prev_other_flagged or prev_other_tone in ("hostile", "dismissive", "critical", "frustrated"):
            add("sarcastic", 0.3)
            add("contemptuous", 0.2)
            damp("playful", 0.5)
            notes.append("emoji_skull_mockery")
    if any(ch in text_s for ch in ("🙄", "😒", "🤡")):
        if s.get("playful", 0) > s.get("frustrated", 0) and prev_other_tone in ("playful", "positive") and not prev_other_flagged:
            notes.append("emoji_teasing")
        else:
            add("dismissive", 0.15)
            add("sarcastic", 0.15)
            if prev_other_flagged or prev_other_tone in ("hostile", "frustrated", "critical"):
                add("contemptuous", 0.12)
                notes.append("emoji_contempt_in_conflict")
    if "🥺" in text_s:
        add("vulnerable", 0.2)
        add("affectionate", 0.1)

    # ---- playful banter context
    other_recent_warm = prev_other_tone in ("playful", "positive") or any(
        (prev_other_tones.get(t, 0) >= 0.4) for t in ("playful", "affectionate", "teasing")
    )
    current_neg = max(emo.get("anger", 0.0), emo.get("disgust", 0.0), s.get("hostile", 0.0), s.get("contemptuous", 0.0))
    if other_recent_warm and PLAYFUL_CUE_RE.search(text_s) and current_neg < 0.45 and not prev_other_flagged:
        add("playful", 0.22)
        add("teasing", 0.12)
        damp("hostile", 0.45)
        damp("contemptuous", 0.35)
        damp("dismissive", 0.6)
        notes.append("banter_with_warm_context")
    elif PLAYFUL_CUE_RE.search(text_s) and current_neg < 0.3 and not prev_other_flagged:
        add("playful", 0.12)

    # ---- terse reply to an emotional / long message -> stonewalling
    if TERSE_RE.match(text_s) and len(prev_other_text) >= 35:
        add("stonewalling", 0.45)
        add("dismissive", 0.35)
        add("annoyed", 0.15)
        notes.append("terse_reply_to_long_message")
    elif TERSE_RE.match(text_s) and (
        prev_other_tone in ("hurt", "vulnerable", "anxious")
        or prev_other_tones.get("vulnerable", 0) >= 0.4
    ):
        add("stonewalling", 0.4)
        add("dismissive", 0.3)
        notes.append("terse_reply_to_vulnerability")

    # ---- vulnerability -> dismissal / criticism
    other_vulnerable = prev_other_tone in ("hurt", "vulnerable", "anxious") or prev_other_tones.get("hurt", 0) >= 0.45 or prev_other_tones.get("vulnerable", 0) >= 0.45
    if other_vulnerable and _dominant(s, ["hurt", "vulnerable", "anxious"]) in ("dismissive", "condescending", "critical", "sarcastic", "hostile", "contemptuous", "stonewalling"):
        add("dismissive" if s.get("dismissive", 0) else "critical", 0.15)
        notes.append("dismisses_vulnerability")
    if prev_other_tone in ("hurt", "vulnerable") and max(s.get("supportive", 0), s.get("affectionate", 0), s.get("reassuring", 0)) >= 0.35:
        add("supportive", 0.15)
        notes.append("supports_vulnerability")

    # ---- apology / repair after conflict
    if APOLOGY_RE.search(text_s):
        prev_conflict = prev_any_flagged or prev_other_flagged or prev_any_tone in ("hostile", "manipulative", "dismissive", "critical", "frustrated") or prev_other_tone in ("hostile", "manipulative", "dismissive", "critical", "frustrated")
        if BARE_SORRY_RE.match(text_s):
            # A bare "sorry"/"like sorry" is low-effort; after hostility it reads
            # as dismissive/passive-aggressive rather than a genuine repair.
            add("dismissive", 0.4)
            add("passive_aggressive", 0.15)
            if prev_conflict:
                add("sarcastic", 0.15)
            damp("apologetic", 0.7)
            damp("accountable", 0.7)
            notes.append("bare_sorry_not_accountable")
        elif prev_conflict:
            add("apologetic", 0.25)
            add("accountable", 0.15)
            notes.append("repair_after_conflict")
        else:
            add("apologetic", 0.1)

    # ---- sarcasm: positive words + negative emoji / conflict context
    if POSITIVE_WORDS_RE.search(text_s) and (NEGATIVE_EMOJI_RE.search(text_s) or "/s" in text_s.lower()):
        add("sarcastic", 0.35)
        add("passive_aggressive", 0.25)
        damp("enthusiastic", 0.5)
        damp("affectionate", 0.5)
        damp("supportive", 0.5)
        notes.append("positive_words_with_negative_marker")

    # ---- "amusement" inside a heated exchange is usually defensive sarcasm,
    # especially when the message is challenging the other person's "joke".
    in_conflict = (
        prev_other_flagged or prev_any_flagged
        or prev_other_tone in ("hostile", "manipulative", "controlling", "dismissive", "critical", "frustrated")
        or prev_any_tone in ("hostile", "manipulative", "controlling", "dismissive", "critical", "frustrated")
    )
    if in_conflict and CONFRONTATION_JOKE_RE.search(text_s):
        damp("playful", 0.5)
        damp("flirty", 0.5)
        damp("enthusiastic", 0.5)
        add("frustrated", 0.25)
        add("annoyed", 0.15)
        notes.append("confrontational_joke_challenge")

    # ---- responding to a flagged / hostile message
    if prev_other_flagged or prev_other_tone in ("hostile", "manipulative", "controlling"):
        if max(s.get("frustrated", 0), s.get("annoyed", 0), s.get("hostile", 0), s.get("defensive", 0), s.get("boundary", 0)) >= 0.25:
            add("defensive", 0.15) if s.get("defensive", 0) >= 0.15 else add("frustrated", 0.08)
            notes.append("responding_to_hostility")
    # ---- own escalation: previous own message hostile and current still friction
    if prev_any_tone in ("hostile", "contemptuous", "manipulative") and max(s.get(t, 0) for t in FRICTION_TONES) >= 0.4:
        add("hostile" if s.get("hostile", 0) >= 0.35 else "frustrated", 0.08)
        notes.append("continuing_conflict")

    # ---- Gen Z sincerity / casual markers
    if re.search(r"\b(?:fr|frfr|ong|no cap|deadass|for real)\b", text_s, re.I) and current_neg < 0.3:
        add("reassuring", 0.12)
        add("affectionate", 0.1) if max(s.get("affectionate", 0), s.get("grateful", 0)) >= 0.25 else None

    # ---- "we're cooked" style resignation vs "you're cooked" attack
    if re.search(r"\byou(?:'re|\s+are|\s+ur)?\s+(?:so\s+|lowkey\s+|highkey\s+)?cooked\b", text_s, re.I):
        add("contemptuous", 0.25)
        add("hostile", 0.2)
        notes.append("slang_you_are_cooked")
    elif re.search(r"\b(?:we'?re|im|i'?m)\s+(?:so\s+)?cooked\b", text_s, re.I):
        add("frustrated", 0.25)
        damp("hostile", 0.5)
        notes.append("slang_we_are_cooked")

    # ---- rhetorical "not my problem" / minimising someone's pain
    if re.search(r"\b(?:we all get hurt|everyone gets hurt|that'?s life|it'?s not that deep|not that deep|you'?re too sensitive|you'?re overreacting)\b", text_s, re.I):
        add("dismissive", 0.25)
        add("condescending", 0.18)
        damp("supportive", 0.6)
        notes.append("minimizing_phrase")

    info["prev_message_id"] = prev_any.get("id")
    info["prev_other_id"] = prev_other.get("id")
    info["prev_other_tone"] = prev_other.get("tone")
    info["notes"] = list(notes)
    return {k: round(_clip(v), 4) for k, v in s.items() if v >= 0.05}, notes, info


# --------------------------------------------------------------------------- helpers
def tone_intensity(scores: Dict[str, float], text: str = "", emo: Optional[Dict[str, float]] = None) -> float:
    emo = emo or {}
    arousal = max(
        emo.get("anger", 0.0), emo.get("annoyance", 0.0), emo.get("joy", 0.0),
        emo.get("excitement", 0.0), emo.get("sadness", 0.0), emo.get("fear", 0.0),
    )
    top = max(scores.values(), default=0.0)
    punct = 0.1 if re.search(r"[!?]{2,}|!{1,}", text or "") else 0.0
    upper = 0.1 if (any(c.isalpha() for c in (text or "")) and sum(c.isupper() for c in (text or "") if c.isalpha()) / max(1, sum(c.isalpha() for c in (text or ""))) > 0.75) else 0.0
    emoji_boost = 0.08 if any(ch in EMOJI_SCORES for ch in (text or "")) else 0.0
    return round(_clip(0.55 * top + 0.35 * arousal + punct + upper + emoji_boost), 3)


def top_tones(
    scores: Dict[str, float],
    k: int = 5,
    minimum: float = 0.15,
    details: Optional[Dict[str, dict]] = None,
) -> List[dict]:
    items = sorted(((lbl, val) for lbl, val in scores.items() if val >= minimum), key=lambda kv: kv[1], reverse=True)[:k]
    out: List[dict] = []
    for lbl, val in items:
        canonical, cluster, valence = TONE_META.get(lbl, ("neutral", "neutral", 0.0))
        info = TONE_INFO.get(lbl, {})
        entry = {
            "label": lbl,
            "score": round(float(val), 3),
            "canonical": canonical,
            "cluster": cluster,
            "valence": valence,
            "icon": info.get("icon", "●"),
            "description": info.get("description", ""),
        }
        if details and lbl in details:
            d = details[lbl]
            entry["why"] = d.get("why", "")
            entry["evidence"] = d.get("evidence", [])
        out.append(entry)
    return out


def dominant_rich_tone(scores: Dict[str, float], exclude: Iterable[str] = ()) -> Optional[str]:
    return _dominant(scores, exclude)


# --------------------------------------------------------------------------- validation / explanations
# Which flags, soft signals and context notes can justify each rich tone.
# Serious tones (hostility, manipulation, gaslighting, control, pressure) MUST
# have direct textual/flag evidence; emotion model scores alone are not enough.
FLAG_TONE_SUPPORT: Dict[str, set] = {
    "hostile": {"toxic", "insult", "obscene", "severe_toxic", "identity_hate", "threat", "aggressive", "all_caps"},
    "contemptuous": {"toxic", "insult", "obscene", "severe_toxic", "identity_hate", "threat", "aggressive", "all_caps", "repeated_insults"},
    "threatening": {"threat", "identity_hate", "severe_toxic"},
    "manipulative": {"manipulation"},
    "guilt_tripping": {"manipulation"},
    "gaslighting": {"gaslighting", "manipulation"},
    "controlling": {"unreasonable demand"},
    "pressuring": {"unreasonable demand"},
    "dismissive": {"dismissive"},
    "condescending": {"dismissive"},
    "critical": {"dismissive"},
}
SOFT_TONE_SUPPORT: Dict[str, set] = {
    "critical": {"you_always_never"},
    "dismissive": {"stonewalling"},
    "stonewalling": {"stonewalling"},
    "pressuring": {"message_burst"},
    "frustrated": {"you_always_never"},
}
CONTEXT_TONE_SUPPORT: Dict[str, set] = {
    "playful": {"banter_with_warm_context", "friendly_shock_humor_banter", "emoji_laugh_cry_playful", "emoji_skull_banter", "emoji_teasing"},
    "teasing": {"banter_with_warm_context", "friendly_shock_humor_banter", "emoji_teasing"},
    "flirty": {"banter_with_warm_context"},
    "supportive": {"supports_vulnerability"},
    "reassuring": {"supports_vulnerability"},
    "vulnerable": {"supports_vulnerability"},
    "hurt": {"dismisses_vulnerability"},
    "dismissive": {"terse_reply_to_long_message", "terse_reply_to_vulnerability", "bare_sorry_not_accountable",
                   "minimizing_phrase", "dismisses_vulnerability", "emoji_contempt_in_conflict"},
    "condescending": {"minimizing_phrase", "dismisses_vulnerability", "emoji_contempt_in_conflict"},
    "stonewalling": {"terse_reply_to_long_message", "terse_reply_to_vulnerability"},
    "passive_aggressive": {"bare_sorry_not_accountable", "positive_words_with_negative_marker"},
    "sarcastic": {"bare_sorry_not_accountable", "positive_words_with_negative_marker"},
    "frustrated": {"confrontational_joke_challenge", "responding_to_hostility", "continuing_conflict", "slang_we_are_cooked"},
    "annoyed": {"confrontational_joke_challenge"},
    "defensive": {"responding_to_hostility"},
    "hostile": {"slang_you_are_cooked"},
    "contemptuous": {"slang_you_are_cooked", "emoji_skull_mockery", "emoji_contempt_in_conflict"},
    "disappointed": {"slang_we_are_cooked"},
}
EMO_TONE_SUPPORT: Dict[str, set] = {
    "affectionate": {"love", "caring", "desire"},
    "supportive": {"caring", "approval", "optimism"},
    "grateful": {"gratitude"},
    "enthusiastic": {"excitement", "joy", "pride"},
    "playful": {"amusement"},
    "flirty": {"desire"},
    "vulnerable": {"sadness", "embarrassment", "nervousness", "fear"},
    "hurt": {"sadness", "disappointment"},
    "disappointed": {"disappointment"},
    "anxious": {"nervousness", "fear"},
    "frustrated": {"anger", "annoyance", "disapproval"},
    "annoyed": {"annoyance"},
    "defensive": {"anger", "disapproval"},
    "critical": {"disapproval"},
    "dismissive": {"disapproval", "disgust"},
    "apologetic": {"remorse"},
    "accountable": {"remorse"},
}
NOTE_HUMAN: Dict[str, str] = {
    "emoji_laugh_cry_playful": "the 😭 emoji works as a laugh in this context",
    "emoji_skull_banter": "the 💀 emoji reads as banter after a warm/funny turn",
    "emoji_skull_mockery": "the 💀 emoji reads as mockery after conflict",
    "emoji_teasing": "the emoji + warm previous turn read as teasing",
    "emoji_contempt_in_conflict": "the emoji lands as contempt inside an active conflict",
    "banter_with_warm_context": "warm banter context from the previous turn",
    "friendly_shock_humor_banter": "close, mutually warm banter: shock-humour/copypasta without hostility or a boundary",
    "terse_reply_to_long_message": "a terse reply to a long message (stonewalling)",
    "terse_reply_to_vulnerability": "a terse reply to an emotional message (stonewalling)",
    "bare_sorry_not_accountable": "a bare 'sorry' that does not own the impact",
    "supports_vulnerability": "responding supportively to the other person's vulnerability",
    "dismisses_vulnerability": "dismissing the other person's vulnerability",
    "repair_after_conflict": "a repair attempt after conflict",
    "positive_words_with_negative_marker": "positive wording paired with a negative marker (sarcasm)",
    "confrontational_joke_challenge": "challenging a 'joke' during an active conflict",
    "responding_to_hostility": "responding defensively to a hostile/flagged message",
    "continuing_conflict": "continuing an escalating conflict",
    "minimizing_phrase": "a phrase that minimizes the other person's feelings",
    "slang_you_are_cooked": "the slang 'you're cooked' used as an insult",
    "slang_we_are_cooked": "the slang 'we're cooked' expressing resignation/frustration",
}
SERIOUS_TONES = {
    "hostile", "contemptuous", "threatening", "manipulative", "guilt_tripping",
    "gaslighting", "controlling", "pressuring", "dismissive", "condescending",
    "sarcastic", "passive_aggressive", "stonewalling", "critical",
}
WARM_RICH_TONES = {
    "affectionate", "supportive", "grateful", "enthusiastic", "reassuring",
    "playful", "flirty", "teasing",
}
CONFLICT_FLIP_NOTES = {
    "positive_words_with_negative_marker", "emoji_skull_mockery",
    "emoji_contempt_in_conflict", "confrontational_joke_challenge",
    "dismisses_vulnerability",
}
HOSTILE_FLAGS = {
    "toxic", "insult", "obscene", "severe_toxic", "identity_hate", "threat",
    "aggressive", "repeated_insults",
}


def _pretty_token(token: str) -> str:
    return token.replace("_", " ")


def _lexicon_snippet(label: str, text: str) -> Optional[str]:
    if not text:
        return None
    for rx, _weight in LEXICON.get(label, []):
        m = rx.search(text)
        if not m:
            continue
        frag = re.sub(r"\s+", " ", m.group(0)).strip()
        frag = frag.strip("^$")
        if frag:
            return frag[:48]
    return None


def _emoji_for(label: str, text: str) -> Optional[str]:
    if not text:
        return None
    for ch in _iter_emoji_chars(text):
        if label in EMOJI_SCORES.get(ch, {}):
            return ch
    return None


def _tone_evidence(
    label: str,
    text: str,
    emo: Dict[str, float],
    flags: Sequence[str],
    soft_flags: Sequence[str],
    notes: Sequence[str],
    is_playful: bool,
    is_positive: bool,
    is_boundary: bool,
) -> Tuple[bool, str, List[str], str]:
    """Return (supported, why, evidence, drop_reason) for one tone label."""
    if label in ("neutral", "matter_of_fact"):
        ev = []
        snip = _lexicon_snippet(label, text)
        if snip:
            ev.append(f"plain wording “{snip}”")
        why = "Plain, low-charge wording with no strong emotional cue."
        return True, why, ev, ""

    flag_set = set(flags or [])
    soft_set = set(soft_flags or [])
    note_set = set(notes or [])

    # Warm/playful tones cannot survive on a message that is explicitly
    # hostile/manipulative or whose context flips the words into sarcasm.
    if label in WARM_RICH_TONES:
        if flag_set & (HOSTILE_FLAGS | {"manipulation", "gaslighting", "unreasonable demand"}):
            return False, "", [], "Warm/playful tone conflicts with the hostile or manipulative flags on this message"
        if note_set & CONFLICT_FLIP_NOTES:
            return False, "", [], "Context turns the warm wording into sarcasm or hostility"

    direct: List[str] = []
    emotional: List[str] = []
    evidence: List[str] = []

    snip = _lexicon_snippet(label, text)
    if snip:
        direct.append(f"the wording “{snip}”")
        evidence.append(f"the wording “{snip}”")
    em = _emoji_for(label, text)
    if em:
        direct.append(f"the {em} emoji")
        evidence.append(f"the {em} emoji")

    if label in ("hostile", "contemptuous", "frustrated"):
        letters = [c for c in text if c.isalpha()]
        if len(letters) >= 8 and sum(c.isupper() for c in letters) / len(letters) >= 0.7:
            direct.append("the all-caps shouting")
            evidence.append("the all-caps shouting")

    hit_flags = sorted(flag_set & FLAG_TONE_SUPPORT.get(label, set()))
    if hit_flags:
        frag = f"the {', '.join(_pretty_token(f) for f in hit_flags[:2])} flag"
        direct.append(frag)
        evidence.append(frag)

    hit_soft = sorted(soft_set & SOFT_TONE_SUPPORT.get(label, set()))
    if hit_soft:
        frag = f"the {', '.join(_pretty_token(s) for s in hit_soft[:2])} context signal"
        direct.append(frag)
        evidence.append(frag)

    hit_notes = [n for n in notes or [] if n in CONTEXT_TONE_SUPPORT.get(label, set())]
    if hit_notes:
        frag = NOTE_HUMAN.get(hit_notes[0], _pretty_token(hit_notes[0]))
        direct.append(frag)
        evidence.append(frag)

    if label == "boundary" and is_boundary:
        direct.append("the boundary rule")
        evidence.append("the boundary rule")
    if label == "playful" and is_playful:
        direct.append("the playful/banter rule")
        evidence.append("the playful/banter rule")
    if label in ("supportive", "reassuring", "positive") and is_positive:
        direct.append("the positive-tone rule")
        evidence.append("the positive-tone rule")

    soft_emo = EMO_TONE_SUPPORT.get(label, set())
    if soft_emo and emo:
        hits = [(k, float(emo.get(k, 0.0) or 0.0)) for k in soft_emo]
        hits.sort(key=lambda kv: kv[1], reverse=True)
        name, val = hits[0]
        threshold = 0.30 if label in WARM_RICH_TONES else 0.22
        if val >= threshold:
            frag = f"a {name} emotional signal ({val:.2f})"
            emotional.append(frag)
            evidence.append(frag)

    # Serious accusations need direct textual/flag/context proof.
    if label in SERIOUS_TONES:
        if direct:
            why = "Supported by " + ", ".join(evidence[:3]) + "."
            return True, why, evidence, ""
        return False, "", [], "No supporting wording, emoji, flag, or context cue for this tone"

    # Warm tones need direct evidence or a fairly strong matching emotion.
    if label in WARM_RICH_TONES:
        if direct:
            why = "Supported by " + ", ".join(evidence[:3]) + "."
            return True, why, evidence, ""
        strong_emo = []
        if emo:
            for k, v in sorted(emo.items(), key=lambda kv: kv[1], reverse=True):
                if k in soft_emo and float(v) >= 0.45:
                    strong_emo.append((k, float(v)))
                    break
        if strong_emo:
            why = f"Supported by a strong {strong_emo[0][0]} emotional signal ({strong_emo[0][1]:.2f})."
            return True, why, evidence, ""
        return False, "", [], "No warm wording, emoji, or strong positive signal supports this tone"

    # Soft/emotional/frustration tones may rely on direct cues or emotion.
    if direct or emotional:
        why = "Supported by " + ", ".join(evidence[:3]) + "."
        return True, why, evidence, ""

    if label in ("apologetic", "accountable", "vulnerable", "hurt", "anxious",
                 "frustrated", "annoyed", "defensive", "disappointed"):
        return False, "", [], "No matching wording, emoji, flag, or emotional signal for this tone"

    return False, "", [], "No supporting evidence for this tone"


def validate_tone_scores(
    scores: Dict[str, float],
    text: str,
    emo: Optional[Dict[str, float]] = None,
    flags: Optional[Sequence[str]] = None,
    soft_flags: Optional[Sequence[str]] = None,
    context_notes: Optional[Sequence[str]] = None,
    is_playful: bool = False,
    is_positive: bool = False,
    is_boundary: bool = False,
) -> Tuple[Dict[str, float], Dict[str, Any]]:
    """Post-flagging validation layer.

    Every tone score must be backed by concrete evidence in the message text,
    an emoji, a classifier flag, a context note, or a matching emotion signal.
    Unsupported tones are dropped instead of leaking into the canonical tone,
    tone chips, prompt hints or tone network.
    """
    emo = emo or {}
    flags = list(flags or [])
    soft_flags = list(soft_flags or [])
    notes = list(context_notes or [])
    validated: Dict[str, float] = {}
    details: Dict[str, Any] = {}
    dropped: List[dict] = []
    kept: List[dict] = []

    for label, raw_score in sorted(scores.items(), key=lambda kv: float(kv[1]), reverse=True):
        score = round(float(raw_score), 4)
        if score < 0.05:
            continue
        if label not in TONE_META:
            dropped.append({"label": label, "score": round(score, 3), "reason": "Unknown tone outside the taxonomy"})
            continue
        ok, why, evidence, drop_reason = _tone_evidence(
            label, text, emo, flags, soft_flags, notes, is_playful, is_positive, is_boundary,
        )
        if not ok:
            dropped.append({"label": label, "score": round(score, 3), "reason": drop_reason})
            continue
        canonical, cluster, valence = TONE_META[label]
        info = TONE_INFO.get(label, {"icon": "●", "description": ""})
        validated[label] = score
        details[label] = {
            "label": label,
            "score": score,
            "canonical": canonical,
            "cluster": cluster,
            "valence": valence,
            "icon": info.get("icon", "●"),
            "description": info.get("description", ""),
            "why": why,
            "evidence": evidence,
        }
        kept.append({"label": label, "score": round(score, 3), "why": why})

    validation = {
        "all_valid": not dropped,
        "kept": kept,
        "dropped": dropped,
        "details": details,
    }
    return validated, validation


def validate_canonical_tone(
    tone: str,
    validated_scores: Dict[str, float],
    flags: Optional[Sequence[str]] = None,
    soft_flags: Optional[Sequence[str]] = None,
    emo: Optional[Dict[str, float]] = None,
    is_playful: bool = False,
    is_positive: bool = False,
    is_boundary: bool = False,
) -> Tuple[str, Optional[str]]:
    """Confirm the canonical tone is backed by validated rich-tone/flag evidence.

    Returns (tone, adjustment_note). If the assigned canonical tone has no
    surviving evidence, it falls back to the best supported canonical tone.
    """
    scores = validated_scores or {}
    flags = set(flags or [])
    soft = set(soft_flags or [])
    emo = emo or {}

    def has_any(*labels: str, thresh: float = 0.25) -> bool:
        return any(float(scores.get(lbl, 0.0) or 0.0) >= thresh for lbl in labels)

    def supported(canon: str) -> bool:
        if canon == "neutral":
            return True
        if canon == "hostile":
            return has_any("hostile", "contemptuous", "threatening") or bool(flags & HOSTILE_FLAGS)
        if canon == "manipulative":
            return has_any("manipulative", "guilt_tripping", "gaslighting", "controlling") or bool(
                flags & {"manipulation", "gaslighting", "unreasonable demand"}
            )
        if canon == "dismissive":
            return has_any("dismissive", "condescending", "sarcastic", "passive_aggressive", "stonewalling") or "dismissive" in flags or "stonewalling" in soft
        if canon == "critical":
            return has_any("critical") or "you_always_never" in soft
        if canon == "pressuring":
            return has_any("pressuring", "controlling") or "unreasonable demand" in flags or "message_burst" in soft
        if canon == "boundary":
            return has_any("boundary", "assertive") or is_boundary
        if canon == "playful":
            return has_any("playful", "teasing", "flirty") or is_playful
        if canon == "positive":
            return has_any(*WARM_RICH_TONES) or is_positive
        if canon == "frustrated":
            return has_any("frustrated", "annoyed", "defensive", "disappointed") or max(
                float(emo.get("anger", 0.0) or 0.0),
                float(emo.get("annoyance", 0.0) or 0.0),
            ) >= 0.35
        return True

    if supported(tone):
        return tone, None

    rank = {
        "neutral": 0, "positive": 1, "playful": 1, "boundary": 2,
        "frustrated": 3, "critical": 4, "dismissive": 4, "pressuring": 4,
        "manipulative": 5, "hostile": 6,
    }
    candidates = set()
    for label, val in scores.items():
        if float(val) < 0.25:
            continue
        canon = TONE_META.get(label, ("neutral",))[0]
        if canon != tone and supported(canon):
            candidates.add(canon)
    for fallback in ("hostile", "manipulative", "dismissive", "critical", "pressuring",
                     "frustrated", "boundary", "playful", "positive"):
        if fallback != tone and supported(fallback):
            candidates.add(fallback)
            break
    if not candidates:
        candidates.add("neutral")
    new_tone = max(candidates, key=lambda c: rank.get(c, 0))
    if new_tone == tone:
        new_tone = "neutral"
    return new_tone, f"{tone} was not supported by the validated evidence; adjusted to {new_tone}"


# --------------------------------------------------------------------------- tone network
ESCALATION_RELATIONS = {"escalation", "provocation", "attack_on_vulnerability", "boundary_pushback", "guilt_shift"}
REPAIR_RELATIONS = {"repair_attempt", "deescalation", "supportive_response"}


def _tone_rank(tone: str) -> int:
    order = {
        "neutral": 0, "positive": 0, "playful": 0,
        "boundary": 1, "frustrated": 2, "critical": 3,
        "dismissive": 3, "pressuring": 3, "manipulative": 4, "hostile": 5,
    }
    return order.get(tone, 0)


def _rich_set(m: dict) -> set:
    scores = m.get("tone_scores")
    if isinstance(scores, dict) and scores:
        return set(scores.keys())
    raw = m.get("tones")
    if isinstance(raw, dict):
        return set(raw.keys())
    if isinstance(raw, list):
        return {x.get("label") for x in raw if isinstance(x, dict) and x.get("label")}
    return set()


def _relation(prev: dict, cur: dict) -> Tuple[str, float]:
    """Name the tone connection between two consecutive/reply messages."""
    pt, ct = prev.get("tone", "neutral"), cur.get("tone", "neutral")
    p_rich = _rich_set(prev)
    c_rich = _rich_set(cur)
    p_flag, c_flag = bool(prev.get("flagged")), bool(cur.get("flagged"))
    prev_friction = pt in ("hostile", "manipulative", "dismissive", "critical", "frustrated", "pressuring") or p_flag
    cur_friction = ct in ("hostile", "manipulative", "dismissive", "critical", "frustrated", "pressuring") or c_flag
    prev_soft = bool(p_rich & SOFT_EMOTIONAL_TONES)
    cur_soft = bool(c_rich & SOFT_EMOTIONAL_TONES)
    prev_warm = pt in ("positive", "playful") or bool(p_rich & WARM_TONES)
    cur_warm = ct in ("positive", "playful") or bool(c_rich & WARM_TONES)
    same_speaker = prev.get("speaker") == cur.get("speaker")

    # Consecutive messages from the same speaker are a continuation/escalation
    # of their own turn, not a cross-speaker attack/repair dynamic.
    if same_speaker:
        if prev_friction and cur_friction:
            if _tone_rank(ct) > _tone_rank(pt):
                return "escalation", 0.6
            return "conflict_exchange", 0.45
        if prev_friction and not cur_friction:
            return "mood_shift", 0.35
        if cur_friction and not prev_friction:
            return "mood_shift", 0.4
        if prev_warm and cur_warm:
            return "affinity", 0.4
        if prev_soft and cur_soft:
            return "shared_vulnerability", 0.5
        return "continuation", 0.3

    # repair after conflict
    if (prev_friction or p_flag) and (cur.get("tone") in ("positive", "boundary", "neutral") or c_rich & {"apologetic", "accountable", "supportive", "reassuring"}):
        if c_rich & {"apologetic", "accountable", "supportive", "reassuring"}:
            return "repair_attempt", 0.8
        return "deescalation", 0.6
    # vulnerability -> support / attack
    if prev_soft:
        if cur_warm or c_rich & {"supportive", "reassuring", "affectionate"}:
            return "supportive_response", 0.75
        if cur_friction:
            if ct in ("dismissive", "hostile", "critical") or c_rich & {"dismissive", "condescending", "critical", "hostile", "contemptuous", "sarcastic"}:
                return "attack_on_vulnerability", 0.85
            return "escalation", 0.65
    # boundary / controlling pushback
    if (pt == "boundary" or "boundary" in p_rich) and cur_friction:
        return "boundary_pushback", 0.75
    if (ct == "boundary" or "boundary" in c_rich) and prev_friction:
        return "boundary_pushback", 0.7
    # accountability / apology -> dismissal or manipulation (DARVO)
    if (p_rich & {"apologetic", "accountable"}) and (c_rich & {"gaslighting", "manipulative", "guilt_tripping", "dismissive"} or ct in ("manipulative", "dismissive")):
        return "guilt_shift", 0.75
    # love cycle: affection right after hostility without repair
    if (prev_friction or p_flag) and cur_warm and not (c_rich & {"apologetic", "accountable", "reassuring"}):
        return "affection_after_conflict", 0.6
    # terse stonewall after an emotional/long message
    if (prev_soft or prev.get("intensity", 0) >= 0.65) and (c_rich & {"stonewalling", "dismissive"} or ct in ("dismissive", "neutral")):
        if ct == "dismissive" or "stonewalling" in c_rich:
            return "stonewalling", 0.7
    # escalation / provocation
    if prev_friction and cur_friction:
        if _tone_rank(ct) > _tone_rank(pt) or (c_flag and not p_flag):
            return "escalation", 0.8
        if ct in ("hostile", "manipulative") and pt in ("hostile", "manipulative"):
            return "provocation", 0.75
        return "conflict_exchange", 0.55
    if prev_warm and cur_friction:
        if ct in ("hostile", "critical", "dismissive", "manipulative") or c_flag:
            return "escalation", 0.7
        return "mood_shift", 0.45
    if prev_friction and cur_warm:
        return "deescalation" if ct != "playful" else "mood_shift", 0.5
    if prev_warm and cur_warm:
        if "playful" in (pt, ct) or p_rich & {"playful", "teasing", "flirty"} or c_rich & {"playful", "teasing", "flirty"}:
            return "banter", 0.55
        return "affinity", 0.5
    if prev_soft and cur_soft:
        return "shared_vulnerability", 0.55
    return "response", 0.35


def build_tone_network(messages: Sequence[dict]) -> dict:
    """Build the tone graph, chains and speaker profiles from analysed messages."""
    nodes: List[dict] = []
    by_id: Dict[int, dict] = {}
    for m in messages:
        rich = m.get("tones") or []
        top_rich = rich[0] if isinstance(rich, list) and rich and isinstance(rich[0], dict) else {}
        top_label = top_rich.get("label") or next(
            (k for k, _ in sorted((m.get("tone_scores") or {}).items(), key=lambda kv: kv[1], reverse=True)),
            m.get("tone", "neutral"),
        )
        top_info = TONE_INFO.get(top_label, {})
        top_meta = TONE_META.get(top_label, (m.get("tone", "neutral"), "neutral", 0.0))
        node = {
            "id": m.get("id"),
            "speaker": m.get("speaker"),
            "tone": m.get("tone", "neutral"),
            "top_tone": top_label,
            "icon": top_rich.get("icon") or top_info.get("icon", "●"),
            "cluster": top_meta[1],
            "tones": m.get("tones", []),
            "intensity": m.get("tone_intensity", 0.0),
            "flagged": bool(m.get("flagged")),
            "severity": m.get("severity", "none"),
            "reactive": bool(m.get("reactive")),
            "reply_to": m.get("reply_to"),
        }
        nodes.append(node)
        by_id[node["id"]] = node

    edges: List[dict] = []
    # map id -> message dict for rich data
    msg_by_id = {m.get("id"): m for m in messages}
    for idx, m in enumerate(messages):
        cur_id = m.get("id")
        if idx == 0:
            continue
        prev = messages[idx - 1]
        pairs = [(prev, "sequence")]
        target_id = m.get("reply_to")
        if target_id is not None and target_id in msg_by_id and target_id != prev.get("id"):
            pairs.append((msg_by_id[target_id], "reply"))
        for source, kind in pairs:
            rel, strength = _relation(source, m)
            edges.append({
                "from_id": source.get("id"),
                "to_id": cur_id,
                "kind": kind,
                "relation": rel,
                "from_tone": source.get("tone", "neutral"),
                "to_tone": m.get("tone", "neutral"),
                "from_speaker": source.get("speaker"),
                "to_speaker": m.get("speaker"),
                "same_speaker": source.get("speaker") == m.get("speaker"),
                "strength": round(strength, 2),
            })

    # escalation chains: contiguous conflict edges
    chains: List[dict] = []
    run: List[int] = []
    run_rels: List[str] = []
    def flush_run() -> None:
        nonlocal run, run_rels
        if len(run) >= 2:
            ids_in = sorted(set(run))
            start_node, end_node = by_id.get(ids_in[0], {}), by_id.get(ids_in[-1], {})
            chains.append({
                "message_ids": ids_in,
                "start_tone": start_node.get("tone"),
                "end_tone": end_node.get("tone"),
                "peak_severity": max((m.get("severity", "none") for m in messages if m.get("id") in ids_in), key=lambda x: {"none": 0, "low": 1, "medium": 2, "high": 3}.get(x, 0), default="none"),
                "relations": run_rels[:],
            })
        run, run_rels = [], []

    seq_edges = [e for e in edges if e["kind"] == "sequence"]
    for e in seq_edges:
        if e["relation"] in ESCALATION_RELATIONS:
            if not run:
                run = [e["from_id"], e["to_id"]]
            else:
                run.append(e["to_id"])
            run_rels.append(e["relation"])
        else:
            if len(run) >= 3:
                flush_run()
            else:
                run, run_rels = [], []
    flush_run()

    repair_arcs = [
        {"from_id": e["from_id"], "to_id": e["to_id"], "relation": e["relation"],
         "from_tone": e["from_tone"], "to_tone": e["to_tone"]}
        for e in edges if e["relation"] in REPAIR_RELATIONS
    ]

    # speaker profiles
    profiles: Dict[str, dict] = {}
    for m in messages:
        sp = m.get("speaker") or "Unknown"
        p = profiles.setdefault(sp, {
            "messages": 0,
            "tone_counts": Counter(),
            "rich_counts": Counter(),
            "clusters": Counter(),
            "flagged": 0,
            "avg_intensity": 0.0,
            "dominant": [],
        })
        p["messages"] += 1
        p["tone_counts"][m.get("tone", "neutral")] += 1
        p["flagged"] += bool(m.get("flagged"))
        p["avg_intensity"] += float(m.get("tone_intensity", 0.0) or 0.0)
        for t in (m.get("tones") or []):
            if isinstance(t, dict):
                lbl = t.get("label")
                if lbl:
                    p["rich_counts"][lbl] += 1
                    p["clusters"][TONE_META.get(lbl, ("neutral", "neutral", 0))[1]] += 1
    for sp, p in profiles.items():
        if p["messages"]:
            p["avg_intensity"] = round(p["avg_intensity"] / p["messages"], 3)
        p["dominant"] = [lbl for lbl, _ in p["rich_counts"].most_common(4)]
        p["tone_counts"] = dict(p["tone_counts"])
        p["rich_counts"] = dict(p["rich_counts"])
        p["clusters"] = dict(p["clusters"])

    transitions = Counter()
    for e in seq_edges:
        transitions[f"{e['from_tone']}→{e['to_tone']}"] += 1
    transition_list = [{"from": k.split("→")[0], "to": k.split("→")[1], "count": v} for k, v in transitions.most_common(8)]

    relation_counts = Counter(e["relation"] for e in edges)
    # overall dynamic
    if any(e["relation"] == "attack_on_vulnerability" for e in edges):
        dynamic = "dismissal_of_vulnerability"
    elif relation_counts.get("repair_attempt", 0) + relation_counts.get("deescalation", 0) >= max(1, relation_counts.get("escalation", 0) + relation_counts.get("provocation", 0)):
        dynamic = "repair_or_deescalation"
    elif relation_counts.get("escalation", 0) + relation_counts.get("provocation", 0) >= 2:
        dynamic = "conflict_escalation"
    elif relation_counts.get("banter", 0) + relation_counts.get("affinity", 0) > 0:
        dynamic = "warm_banter"
    else:
        dynamic = "neutral_exchange"

    # readable summary
    pieces = []
    for e in seq_edges:
        if e["relation"] in ("escalation", "provocation", "attack_on_vulnerability", "boundary_pushback", "guilt_shift"):
            pieces.append(f"#{e['from_id']} {e['from_tone']}→#{e['to_id']} {e['to_tone']} ({e['relation']})")
        if len(pieces) >= 4:
            break
    for e in repair_arcs[:2]:
        pieces.append(f"repair #{e['from_id']}→#{e['to_id']} ({e['to_tone']})")
    summary = (
        f"Tone flow: dominant dynamic = {dynamic}; "
        f"strongest connections: {', '.join(pieces) if pieces else 'no strong conflict/repair links'}"
    )
    return {
        "nodes": nodes,
        "edges": edges,
        "speaker_profiles": profiles,
        "transitions": transition_list,
        "relation_counts": dict(relation_counts),
        "escalation_chains": chains,
        "repair_arcs": repair_arcs,
        "dynamic": dynamic,
        "summary": summary,
    }
