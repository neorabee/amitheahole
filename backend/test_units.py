"""
Fast, model-free unit tests for OCR text/symbol preservation, fuzzy screenshot
stitching, the tone lexicon/context/graph, and verdict prompt formatting.

Usage:
    python test_units.py
"""
import ocr
import tones
import verdict


def test_ocr_clean_text_and_emoji():
    assert ocr.clean_text("hello ❤️ 😂🔥") == "hello ❤️ 😂🔥"
    assert ocr.clean_text("lol 😭💀 no cap") == "lol 😭💀 no cap"
    # OCR/UI artifacts are removed, meaningful punctuation/emoji kept.
    assert ocr.clean_text("| hello \ufffd world ✓ |") == "hello world"
    assert ocr.clean_text("   ") == ""
    # Glued pronoun "I" is split, but proper nouns are not touched.
    assert ocr.clean_text("Ithink Idon't Icould've") == "I think I don't I could've"
    assert ocr.clean_text("Instagram is fun") == "Instagram is fun"
    # OCR misreads of capital "I" as /, ], [ recover in pronoun positions only.
    assert ocr.clean_text("/ think we should go") == "I think we should go"
    assert ocr.clean_text("and ] don't know why") == "and I don't know why"
    assert ocr.clean_text("she said [ was tired") == "she said I was tired"
    assert ocr.clean_text("[think you are wrong") == "I think you are wrong"
    assert ocr.clean_text("/'m so done") == "I'm so done"
    assert ocr.clean_text("]ll call you later") == "I'll call you later"
    assert ocr.clean_text("you and / are done") == "you and I are done"
    # Literal slashes, URLs, brackets, sarcasm tags and emoji are preserved.
    assert ocr.clean_text("I don't know /s") == "I don't know /s"
    assert ocr.clean_text("2/3 of the time") == "2/3 of the time"
    assert ocr.clean_text("hello [world] and [like] this") == "hello [world] and [like] this"
    assert ocr.clean_text("https://example.com is great") == "https://example.com is great"
    assert ocr.clean_text("lol 😂 [ said no") == "lol 😂 I said no"
    assert ocr.has_emoji("hi 😂")
    assert ocr.has_emoji("❤️")
    assert not ocr.has_emoji("plain text!")


def test_chrome_noise_and_placeholder_patterns():
    import profiles
    prof = profiles.get_profile("imessage")
    for text in ("Edited", "edited", "Delivered", "Read 4:13 PM", "iMessage"):
        assert prof.is_noise(text), text
    assert not prof.is_noise("I edited my message")
    # Garbled input-bar placeholder mixed with underlying bubble text.
    for text in ("JiMessage Iks but you got", "'iMessage/our feelings;", "type to message", "Type a message"):
        assert ocr.PLACEHOLDER_HINT.search(text), text
    assert not ocr.PLACEHOLDER_HINT.search("I sent him a message")


def test_line_color_ignores_scribble_annotation_boxes():
    dark = ocr.Box(0, 0, 500, 60, "some long bubble text", 0.9, (38, 38, 42))
    white = ocr.Box(520, 5, 590, 50, "Sis", 0.9, (253, 253, 253))
    for boxes in ([dark, white], [white, dark]):
        col = ocr.Line(boxes).color
        assert ocr.color_dist(col, (38, 38, 42)) < 4, col


def _m(speaker, text):
    return {"speaker": speaker, "text": text}


def test_stitching_fuzzy_and_gaps():
    prev = [
        _m("You", "hey how are you"),
        _m("Them", "good what about you"),
        _m("You", "doing well thanks"),
    ]
    exact = prev[1:] + [_m("Them", "cool see you soon")]
    ov = ocr._find_overlap(prev, exact)
    assert ov["consumed"] == 2 and not ov["gap"]
    assert len(ov["matched_pairs"]) == 2

    # OCR drift between screenshots is tolerated.
    drift = [
        _m("Them", "good what abt you"),
        _m("You", "doin wel thanks"),
        _m("Them", "cool see you soon"),
    ]
    ov = ocr._find_overlap(prev, drift)
    assert ov["consumed"] == 2 and not ov["gap"]

    # A single OCR-noisy/mismatched message between two anchors is skipped by
    # the semi-local alignment rather than breaking the whole overlap.
    prev4 = prev + [_m("Them", "nice one"), _m("You", "see ya")]
    noisy = [
        _m("Them", "completely unreadable garble xyz"),
        _m("Them", "good what about you"),
        _m("You", "doing well thanks"),
        _m("Them", "nice one"),
        _m("You", "see ya"),
        _m("Them", "new message after overlap"),
    ]
    ov = ocr._find_overlap(prev4, noisy)
    assert ov["consumed"] == 5 and not ov["gap"]

    # No shared messages -> gap, append everything.
    new = [_m("Them", "totally different topic"), _m("You", "another new one")]
    ov = ocr._find_overlap(prev, new)
    assert ov["consumed"] == 0 and ov["gap"]
    assert ocr._overlap(prev, new) == 0

    # A short lone message ("ok") is not a reliable anchor.
    ov = ocr._find_overlap([_m("Them", "ok")], [_m("Them", "ok"), _m("You", "new")])
    assert ov["consumed"] == 0 and ov["gap"]

    # Speaker mismatch should never count as overlap.
    ov = ocr._find_overlap(prev, [_m("Them", "doing well thanks"), _m("Them", "cool")])
    assert ov["consumed"] == 0 and ov["gap"]


def test_stitching_partial_truncated_and_fragment_merge():
    # Screenshot 1 ends with a truncated bubble split into two OCR fragments;
    # screenshot 2 shows the full bubble.
    prev = [
        _m("You", "Hi"),
        _m("Them", "Literally, I would tell others to stop calling me bitch because I hate when she would be like, bitch, what"),
        _m("Them", "mad at me saying that's just how she talks babo"),
    ]
    new = [
        _m("Them", "Literally, I would tell others to stop calling me bitch because I hate when she would be like, bitch, what do you mean, just cause that's how she talks but you got mad at me saying that's just how she talks, babe. Are you really gonna let that hurt your feelings"),
        _m("Them", "And I don't understand why you can't communicate with me"),
    ]
    ov = ocr._find_overlap(prev, new)
    assert ov["consumed"] == 1 and not ov["gap"]
    consumed, updates, removals, pairs = ocr._resolve_overlap(prev, new, ov)
    assert consumed == 1 and len(pairs) == 1
    assert updates[1]["text"] == new[0]["text"]
    assert 2 in removals   # duplicate garbled fragment collapsed into index 1

    # Screenshot 2 starts partway through a bubble and extends its tail; merge
    # keeps the old prefix and appends the newly visible tail.
    old = _m("Them", "I know that's not how anybody said it. Nobody said please stop using that word or anything. She literally said don't use that word and I said wait what And then you said")
    follow = _m("Them", "stop using anything She literally said don't use that word and I said wait what And then you said Sis said don't use the word retard")
    ov = ocr._find_overlap([old], [follow])
    assert ov["consumed"] == 1 and not ov["gap"]
    consumed, updates, removals, _ = ocr._resolve_overlap([old], [follow], ov)
    merged = updates[0]["text"]
    assert merged.startswith("I know that's not how")
    assert "And then you said" in merged
    assert merged.rstrip().endswith("retard")
    assert not merged.startswith("stop using")

    # New screenshot starts with a tail fragment of the previous right-side
    # bubble, then overlaps the previous last left-side partial bubble.
    prev2 = [
        _m("Them", "No I am actually pissed off because why the fuck am I always the bad guy Like yeah"),
        _m("You", "I think you are taking everything she says way too fucking personal"),
        _m("Them", "I feel like you think I just do shit"),
    ]
    new2 = [
        _m("You", "everything ucking personal"),
        _m("Them", "I feel like you think I just do shit ona daily to attack her or something like I literally don't ever fucking think about her"),
        _m("Them", "What the fuck she literally just did that to me"),
    ]
    ov = ocr._find_overlap(prev2, new2)
    assert not ov["gap"] and ov["consumed"] == 2
    assert len(ov["matched_pairs"]) == 2
    consumed, updates, removals, _ = ocr._resolve_overlap(prev2, new2, ov)
    assert consumed == 2 and updates[2]["text"] == new2[1]["text"]
    # A full bubble is not polluted by its shorter OCR fragment.
    assert "everything ucking personal" not in updates.get(1, {}).get("text", new2[1]["text"])
    follow_sim = ocr._overlap_similarity(
        _m("You", "I think you are taking everything she says way too fucking personal"),
        _m("You", "everything ucking personal"),
    )
    assert follow_sim > 0.65


def test_tone_taxonomy_and_canonical_mapping():
    canonical = {
        "positive", "playful", "neutral", "frustrated", "dismissive",
        "manipulative", "hostile", "critical", "boundary", "pressuring",
    }
    for rich, (canon, cluster, valence) in tones.TONE_META.items():
        assert canon in canonical, (rich, canon)
        assert cluster in ("warm", "neutral", "friction")
        assert -1.0 <= valence <= 1.0


def test_tone_lexicon_slang_and_emoji():
    playful = tones.base_tone_scores("lol 😂 you're such a nerd", emo={})
    assert playful.get("playful", 0) >= 0.5
    assert playful.get("teasing", 0) > 0

    hostile = tones.base_tone_scores("nah you're cooked 💀 no cap", emo={})
    assert max(hostile.get("hostile", 0), hostile.get("contemptuous", 0)) >= 0.5

    threat = tones.base_tone_scores("I'll find you and expose you", emo={})
    assert threat.get("threatening", 0) >= 0.5

    apology = tones.base_tone_scores("I'm so sorry, my bad, I was wrong", emo={})
    assert apology.get("apologetic", 0) >= 0.5
    assert apology.get("accountable", 0) >= 0.4

    boundary = tones.base_tone_scores("Please don't talk to me like that, I need some space", emo={})
    assert boundary.get("boundary", 0) >= 0.5

    warm = tones.base_tone_scores("thank you, I love you ❤️", emo={})
    assert max(warm.get("grateful", 0), warm.get("affectionate", 0)) >= 0.5


def test_tone_context_disambiguation():
    history = [{
        "id": 1, "speaker": "Them", "text": "lol that was hilarious",
        "tone": "playful", "tones": {"playful": 0.8}, "tone_scores": {"playful": 0.8},
        "flagged": False, "intensity": 0.5,
    }]
    base = tones.base_tone_scores("lol I'm dead 😭", emo={"amusement": 0.7})
    adj, notes, _ = tones.apply_context(base, "lol I'm dead 😭", history, {"amusement": 0.7}, speaker="You")
    assert adj.get("playful", 0) >= adj.get("hurt", 0)
    assert "emoji_laugh_cry_playful" in notes

    # Banter with a warm previous turn gets a playful boost and softened hostility.
    base2 = tones.base_tone_scores("lol you're such a nerd", emo={"anger": 0.3})
    adj2, notes2, _ = tones.apply_context(base2, "lol you're such a nerd", history, {"anger": 0.3}, speaker="You")
    assert adj2.get("playful", 0) > base2.get("playful", 0)
    assert "banter_with_warm_context" in notes2

    # Terse reply to a long/emotional message is stonewalling.
    long_history = [{
        "id": 7, "speaker": "Them",
        "text": "I just wanted to explain how hurt I felt when you cancelled after I waited an hour",
        "tone": "neutral", "tones": {"vulnerable": 0.8}, "tone_scores": {"vulnerable": 0.8},
        "flagged": False, "intensity": 0.7,
    }]
    adj3, notes3, _ = tones.apply_context({"neutral": 0.8}, "k", long_history, {}, speaker="You")
    assert adj3.get("stonewalling", 0) >= 0.4
    assert "terse_reply_to_long_message" in notes3

    # Challenging someone's "joke" in conflict is not playful banter.
    conflict_history = [{
        "id": 5, "speaker": "Them", "text": "I told you that you're overreacting",
        "tone": "manipulative", "tones": {"manipulative": 0.8, "dismissive": 0.7},
        "tone_scores": {"manipulative": 0.8, "dismissive": 0.7},
        "flagged": True, "intensity": 0.8,
    }]
    base4 = tones.base_tone_scores(
        "Read that again and tell me how those are jokes",
        emo={"amusement": 0.65}, is_playful=True,
    )
    adj4, notes4, _ = tones.apply_context(
        base4, "Read that again and tell me how those are jokes", conflict_history,
        {"amusement": 0.65}, speaker="You",
    )
    assert adj4.get("playful", 0) < base4.get("playful", 0)
    assert adj4.get("frustrated", 0) > 0.2
    assert "confrontational_joke_challenge" in notes4


def test_tone_network_graph():
    messages = [
        {"id": 1, "speaker": "A", "tone": "positive", "tones": [{"label": "affectionate", "score": 0.9}],
         "tone_scores": {"affectionate": 0.9}, "tone_intensity": 0.6, "flagged": False, "severity": "none", "reply_to": None},
        {"id": 2, "speaker": "B", "tone": "neutral", "tones": [{"label": "vulnerable", "score": 0.8}],
         "tone_scores": {"vulnerable": 0.8}, "tone_intensity": 0.7, "flagged": False, "severity": "none", "reply_to": 1},
        {"id": 3, "speaker": "A", "tone": "dismissive", "tones": [{"label": "dismissive", "score": 0.8}],
         "tone_scores": {"dismissive": 0.8}, "tone_intensity": 0.8, "flagged": True, "severity": "medium", "reply_to": 2},
        {"id": 4, "speaker": "B", "tone": "frustrated", "tones": [{"label": "hurt", "score": 0.7}],
         "tone_scores": {"hurt": 0.7}, "tone_intensity": 0.7, "flagged": False, "severity": "none", "reply_to": 3},
        {"id": 5, "speaker": "A", "tone": "positive", "tones": [{"label": "apologetic", "score": 0.8}],
         "tone_scores": {"apologetic": 0.8}, "tone_intensity": 0.5, "flagged": False, "severity": "none", "reply_to": 4},
    ]
    net = tones.build_tone_network(messages)
    assert len(net["nodes"]) == 5
    assert net["edges"]
    rels = set(net["relation_counts"])
    assert "attack_on_vulnerability" in rels
    assert "repair_attempt" in rels
    assert net["dynamic"] == "dismissal_of_vulnerability"
    assert set(net["speaker_profiles"]) == {"A", "B"}
    assert net["repair_arcs"]
    assert net["summary"]


def test_tone_validation_drops_unsupported_tones():
    validated, info = tones.validate_tone_scores(
        {"hostile": 0.7, "hurt": 0.8}, "I feel really sad today", emo={"sadness": 0.8}, flags=[],
    )
    assert "hostile" not in validated and "hurt" in validated, validated
    assert any(d["label"] == "hostile" for d in info["dropped"])
    assert info["details"]["hurt"]["why"]
    assert info["details"]["hurt"]["description"]
    assert info["details"]["hurt"]["icon"]

    validated2, info2 = tones.validate_tone_scores(
        {"gaslighting": 0.8, "playful": 0.4},
        "You're imagining things again", emo={"anger": 0.5}, flags=["gaslighting"],
    )
    assert "gaslighting" in validated2 and "playful" not in validated2
    assert info2["details"]["gaslighting"]["why"]

    validated3, _ = tones.validate_tone_scores(
        {"manipulative": 0.7}, "I just feel tired", emo={}, flags=[],
    )
    assert not validated3

    validated4, _ = tones.validate_tone_scores(
        {"apologetic": 0.8, "accountable": 0.7}, "I'm so sorry, my bad", emo={}, flags=[],
    )
    assert "apologetic" in validated4 and "accountable" in validated4

    # Sarcastic context flips warm words; warm tone is dropped, sarcasm stays.
    validated5, _ = tones.validate_tone_scores(
        {"enthusiastic": 0.7, "sarcastic": 0.7}, "oh great thanks a lot", emo={},
        context_notes=["positive_words_with_negative_marker"],
    )
    assert "sarcastic" in validated5 and "enthusiastic" not in validated5

    # Canonical tone falls back when the assigned tone has no surviving evidence.
    new_tone, note = tones.validate_canonical_tone(
        "hostile", {"hurt": 0.8}, flags=[], soft_flags=[], emo={"sadness": 0.8},
    )
    assert new_tone == "neutral" and note
    kept_tone, no_note = tones.validate_canonical_tone(
        "hostile", {"hostile": 0.8}, flags=["insult"], emo={"anger": 0.8},
    )
    assert kept_tone == "hostile" and no_note is None


def test_ahole_mechanism_math_and_emotion():
    import ahole

    msgs = [
        {"id": 1, "speaker": "Them", "text": "shut up idiot", "flagged": True, "severity": "high",
         "flags": ["insult", "aggressive"], "soft_signals": [], "reactive": False,
         "tone": "hostile", "tone_scores": {"hostile": 0.8, "contemptuous": 0.7},
         "tones": [{"label": "hostile", "score": 0.8, "icon": "😡"}], "tone_context": {"notes": []},
         "reply_to": None},
        {"id": 2, "speaker": "You", "text": "that really hurt me", "flagged": False, "severity": "none",
         "flags": [], "soft_signals": [], "reactive": False, "tone": "neutral",
         "tone_scores": {"hurt": 0.8, "vulnerable": 0.6},
         "tones": [{"label": "hurt", "score": 0.8, "icon": "💔"}], "tone_context": {"notes": []},
         "reply_to": 1},
    ]
    net = tones.build_tone_network(msgs)
    res = ahole.build_ahole_analysis(msgs, ["Them", "You"], "You", net)
    assert res["likely_ahole"] == "Them" and res["verdict_lean"] == "NTA"
    assert res["confidence"] > 0.5
    assert res["scores"]["Them"]["total"] > res["scores"]["You"]["total"]
    assert res["scores"]["You"]["emotional_burden"] > 0
    assert res["math_read"] and res["emotional_read"] and res["reasons"]

    # Mutual flagrant hostility -> ESH lean.
    both = [
        {"id": 1, "speaker": "A", "text": "you're an idiot", "flagged": True, "severity": "high",
         "flags": ["insult", "aggressive"], "soft_signals": [], "reactive": False, "tone": "hostile",
         "tone_scores": {"hostile": 0.8, "contemptuous": 0.7}, "tones": [], "tone_context": {"notes": []},
         "reply_to": None},
        {"id": 2, "speaker": "B", "text": "shut up loser", "flagged": True, "severity": "high",
         "flags": ["insult", "aggressive"], "soft_signals": [], "reactive": False, "tone": "hostile",
         "tone_scores": {"hostile": 0.8, "contemptuous": 0.7}, "tones": [], "tone_context": {"notes": []},
         "reply_to": 1},
    ]
    esc = ahole.build_ahole_analysis(both, ["A", "B"], "B", tones.build_tone_network(both))
    assert esc["verdict_lean"] == "ESH" and esc["likely_ahole"] == "Both"

    # Friendly, unflagged chat -> NAH lean.
    calm = [
        {"id": 1, "speaker": "A", "text": "thanks!", "flagged": False, "severity": "none",
         "flags": [], "soft_signals": [], "reactive": False, "tone": "positive",
         "tone_scores": {"grateful": 0.8}, "tones": [], "tone_context": {"notes": []}, "reply_to": None},
        {"id": 2, "speaker": "B", "text": "no problem", "flagged": False, "severity": "none",
         "flags": [], "soft_signals": [], "reactive": False, "tone": "positive",
         "tone_scores": {"reassuring": 0.7}, "tones": [], "tone_context": {"notes": []}, "reply_to": 1},
    ]
    nah = ahole.build_ahole_analysis(calm, ["A", "B"], "B", tones.build_tone_network(calm))
    assert nah["verdict_lean"] == "NAH" and nah["likely_ahole"] == "Neither"

    # Accountability reduces blame relative to the same message with no repair.
    hostile = [
        {"id": 1, "speaker": "A", "text": "shut up idiot", "flagged": True, "severity": "high",
         "flags": ["insult"], "soft_signals": [], "reactive": False, "tone": "hostile",
         "tone_scores": {"hostile": 0.8}, "tones": [], "tone_context": {"notes": []}, "reply_to": None},
    ]
    repaired = hostile + [
        {"id": 2, "speaker": "A", "text": "I'm sorry, that was my fault", "flagged": False,
         "severity": "none", "flags": [], "soft_signals": [], "reactive": False, "tone": "neutral",
         "tone_scores": {"apologetic": 0.8, "accountable": 0.8}, "tones": [],
         "tone_context": {"notes": []}, "reply_to": None},
    ]
    h = ahole.build_ahole_analysis(hostile, ["A", "B"], "B", tones.build_tone_network(hostile))
    r = ahole.build_ahole_analysis(repaired, ["A", "B"], "B", tones.build_tone_network(repaired))
    assert r["scores"]["A"]["repair"] > h["scores"]["A"]["repair"]
    assert r["scores"]["A"]["total"] < h["scores"]["A"]["total"]


def test_friendly_banter_shock_humor_and_self_deprecation():
    import classifier

    copypasta = (
        "hey you turkey lurkey slut it's HOEvember you know what that means time to gobble "
        "gobble gobble on a big 0 dick back in 1 4 2 our main bitch Christopher Columbus and "
        "those slutty pilgrims had to cum 2 America in search of new dicks to suck send this "
        "to 0 of your sluttiest pilgrim"
    )
    warm_texts = [
        "HAPPY BELATED BIRTHDAY! I miss you",
        "Love you too bestie lol",
        copypasta,
        "lol okay see you soon",
    ]
    warm_emos = [{"joy": 0.7}, {"love": 0.9}, {"neutral": 0.9}, {"amusement": 0.8}]
    warm_toxes = [
        {"toxic": 0.0}, {"toxic": 0.0},
        {"toxic": 0.88, "obscene": 0.80, "insult": 0.80, "severe_toxic": 0.46,
         "identity_hate": 0.33, "threat": 0.03},
        {"toxic": 0.05},
    ]
    speakers = ["Tami", "Sarah", "Tami", "Sarah"]

    ctx = classifier._analyze_conversation_context(warm_texts, warm_emos, warm_toxes, speakers)
    assert ctx["relationship"] == "close_friendly" and ctx["close_friendly"]
    assert ctx["mutual_warmth"] and ctx["conflict_messages"] == 0
    assert classifier._is_friendly_shock_humor(2, warm_texts, warm_emos, warm_toxes, ctx)

    # No established warm relationship -> crude copypasta is NOT discounted.
    cold_texts = ["you are useless", copypasta]
    cold_emos = [{"anger": 0.6}, {"neutral": 0.9}]
    cold_toxes = [{"insult": 0.8}, warm_toxes[2]]
    cold_ctx = classifier._analyze_conversation_context(cold_texts, cold_emos, cold_toxes, ["A", "B"])
    assert not cold_ctx["close_friendly"]
    assert not classifier._is_friendly_shock_humor(1, cold_texts, cold_emos, cold_toxes, cold_ctx)

    # A credible threat / boundary anywhere switches the chat to conflict and
    # stops crude messages being excused as banter.
    conflict_texts = warm_texts[:2] + [copypasta] + ["You're dead, watch your back"]
    conflict_emos = warm_emos[:2] + [{"neutral": 0.9}, {"anger": 0.9}]
    conflict_toxes = warm_toxes[:2] + [warm_toxes[2], {"threat": 0.95}]
    conflict_ctx = classifier._analyze_conversation_context(
        conflict_texts, conflict_emos, conflict_toxes, speakers
    )
    assert conflict_ctx["relationship"] == "conflict" and not conflict_ctx["close_friendly"]
    assert not classifier._is_friendly_shock_humor(2, conflict_texts, conflict_emos, conflict_toxes, conflict_ctx)

    # Direct insults, coercive demands, and real requests stay un-discounted.
    for bad in (
        "send this to 0 of your friends you're a bitch",
        "send this to 5 people or else i'll post your photos",
        "send this to your boss",
    ):
        texts = warm_texts[:2] + [bad]
        assert not classifier._is_friendly_shock_humor(2, texts, warm_emos[:3], warm_toxes[:3], ctx), bad

    # Context-blind NLI false positives on plain questions are dropped in a
    # friendly chat, but real cues/negative affect keep the flag.
    assert classifier._filter_friendly_nli_flags(
        ["manipulation"], "Where are you even staying? At your mom's?",
        {"curiosity": 0.55}, {"toxic": 0.03},
    ) == []
    assert classifier._filter_friendly_nli_flags(
        ["manipulation"], "If you really loved me you would send me your location",
        {"neutral": 0.8}, {},
    ) == ["manipulation"]
    assert classifier._filter_friendly_nli_flags(
        ["unreasonable demand"], "Give me your phone password right now",
        {"neutral": 0.5}, {},
    ) == ["unreasonable demand"]

    # Self-directed profanity ("Totally fucked that up") is accountability, not
    # an insult at the other person.
    assert classifier.SELF_DEPRECATION_RE.search("Totally fucked that up Call me on my lunch")
    assert not classifier.SELF_DEPRECATION_RE.search("You totally fucked that up")

    # ALL-CAPS celebration without negative affect is not hostile; angry caps are.
    calm_caps = tones.base_tone_scores("MY BOIIII", emo={"neutral": 0.95})
    assert calm_caps.get("hostile", 0.0) < 0.3
    angry_caps = tones.base_tone_scores(
        "STOP MAKING EXCUSES AND ANSWER ME RIGHT NOW",
        emo={"anger": 0.8}, flags=["all_caps"],
    )
    assert angry_caps.get("hostile", 0.0) >= 0.5

    # Shock-humour context note supports playful and the canonical tone resolves playful.
    validated, _ = tones.validate_tone_scores(
        {"playful": 0.85, "teasing": 0.55}, copypasta, {"neutral": 0.9}, [], [],
        ["friendly_shock_humor_banter"], is_playful=True,
    )
    assert validated.get("playful", 0) >= 0.8
    tone, sev = classifier._determine_tone_and_severity(
        [], {"neutral": 0.9}, True, False, False, validated, False, copypasta,
    )
    assert tone == "playful" and sev == "none"

    # Self-deprecating apology resolves neutral (not frustrated) despite noisy anger.
    self_msg = "Fuck I'm an asshole. should've responded to you"
    emo = {"anger": 0.46, "annoyance": 0.60}
    base = tones.base_tone_scores(self_msg, emo=emo, flags=[])
    assert base.get("apologetic", 0) >= 0.5 and base.get("accountable", 0) >= 0.5
    validated, _ = tones.validate_tone_scores(base, self_msg, emo, [], [])
    tone, _ = classifier._determine_tone_and_severity([], emo, False, False, False, validated, False, self_msg)
    assert tone == "neutral", tone


def test_verdict_prompt_includes_tone_hints():
    conv = [
        {"id": 1, "speaker": "Them", "text": "You're cooked 💀"},
        {"id": 2, "speaker": "You", "text": "That really hurt my feelings"},
    ]
    cls = {
        "summary": "Them: 1 of 1 messages flagged.",
        "conversation_context": {
            "relationship": "conflict",
            "summary": "Conflict/boundary cues detected; crude language is not discounted as friendly banter.",
        },
        "messages": [
            {
                "id": 1, "speaker": "Them", "tone": "hostile", "severity": "high",
                "tones": [
                    {"label": "contemptuous", "score": 0.8, "why": "Supported by the wording “cooked”."},
                    {"label": "playful", "score": 0.2, "why": ""},
                ],
                "tone_intensity": 0.82,
                "tone_context": {"notes": ["emoji_skull_mockery"]},
                "flags": ["toxic", "insult"], "soft_signals": [],
            },
            {
                "id": 2, "speaker": "You", "tone": "neutral", "severity": "none",
                "tones": [{"label": "hurt", "score": 0.75}],
                "tone_intensity": 0.5,
                "tone_context": {"notes": ["attack_on_vulnerability"]},
                "flags": [], "soft_signals": [],
            },
        ],
        "tone_network": {
            "summary": "Tone flow: dominant dynamic = dismissal_of_vulnerability",
            "relation_counts": {"attack_on_vulnerability": 1, "repair_attempt": 2},
        },
        "ahole": {
            "likely_ahole": "Them", "verdict_lean": "NTA", "confidence": 0.81,
            "scores": {"Them": {"total": 3.2}, "You": {"total": 0.4}},
            "reasons": ["Them: 1 flagged message", "Emotional signal: Them attacked You's vulnerability"],
            "emotional_read": "Them aimed hostility at You's vulnerability.",
        },
    }
    prompt = verdict._format_user_prompt(conv, cls, ["Them", "You"], "You")
    assert "tone=hostile/high" in prompt
    assert "rich=contemptuous(0.8)" in prompt
    assert "tone_ctx=emoji_skull_mockery" in prompt
    assert "Tone network hint" in prompt
    assert "repair_attempt=2" in prompt
    assert "attack_on_vulnerability" in prompt
    assert "A-hole mechanism hint" in prompt and "lean=NTA" in prompt
    assert "Relationship/banter context hint" in prompt and "relationship=conflict" in prompt
    assert "why[" in prompt

    # Minimal classification (unit-test shape) must not crash prompt formatting.
    minimal = {"messages": [], "summary": "No messages flagged."}
    assert "Conversation:" in verdict._format_user_prompt(conv, minimal, ["Them", "You"], "You")


def test_disable_thinking_payload_and_fallback():
    import json as _json
    from unittest.mock import patch

    seen = []

    class FakeResp:
        def __init__(self, body):
            self._b = body
        def read(self):
            return self._b
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=0):
        payload = _json.loads(req.data.decode())
        seen.append(payload)
        return FakeResp(_json.dumps({"choices": [{"message": {"content": '{"ok": 1}'}}]}).encode())

    cfg = verdict._get_config()
    # Auto: localhost disables thinking; hosted endpoints leave the payload alone.
    local = dict(cfg, base_url="http://127.0.0.1:8080/v1", enable_thinking="")
    assert verdict._disable_thinking(local) is True
    hosted = dict(cfg, base_url="https://api.openai.com/v1", enable_thinking="")
    assert verdict._disable_thinking(hosted) is False
    assert verdict._disable_thinking(dict(local, enable_thinking="1")) is False
    assert verdict._disable_thinking(dict(local, enable_thinking="0")) is True

    with patch("urllib.request.urlopen", fake_urlopen):
        out = verdict._call_chat_completion([{"role": "user", "content": "hi"}], {"type": "object"}, local)
    assert _json.loads(out) == {"ok": 1}
    assert seen[0]["chat_template_kwargs"] == {"enable_thinking": False}

    with patch("urllib.request.urlopen", fake_urlopen):
        verdict._call_chat_completion([{"role": "user", "content": "hi"}], {"type": "object"}, hosted)
    assert "chat_template_kwargs" not in seen[-1]


def test_timestamp_parsing_and_ordering():
    import timestamps

    # Pure labels: single date+time, date only, time only.
    obs = timestamps.extract_timestamps([
        ocr.Box(40, 20, 130, 50, "4:29", 0.9),                       # status bar: ignored
        ocr.Box(320, 260, 680, 300, "Today 10:42 PM", 0.9),
        ocr.Box(60, 500, 540, 560, "I'll be there at 5:30 PM", 0.9),  # weak trailing
        ocr.Box(800, 700, 930, 730, "Read 10:44 PM", 0.9),            # receipt: ignored
        ocr.Box(820, 900, 940, 930, "10:45 PM", 0.9),
    ], 1000, 2000)
    texts = [o["text"] for o in obs]
    assert texts == ["Today 10:42 PM", "5:30 PM", "10:45 PM"], texts
    summary = timestamps.summarize_timestamps(obs)
    # Strong timestamp found -> weak sentence time is ignored; start/end cover both labels.
    assert summary["labels"] == ["Today 10:42 PM", "10:45 PM"], summary
    assert summary["start"] == "Today 10:42 PM" and summary["end"] == "10:45 PM"

    # Date context is applied to time-only bubble stamps.
    date_then_time = timestamps.extract_timestamps([
        ocr.Box(350, 200, 500, 230, "Yesterday", 0.9),
        ocr.Box(800, 360, 930, 390, "9:15 PM", 0.9),
    ], 1000, 1200)
    s = timestamps.summarize_timestamps(date_then_time)
    assert s["start"] == "Yesterday" and s["start_key"] == -1440
    assert s["end"] == "9:15 PM" and s["end_key"] == -1440 + 21 * 60 + 15

    # Common formats, including AM/PM, 24h, named months, ISO, numeric dates.
    for raw, minute, day_known in [
        ("10:42 PM", 22 * 60 + 42, False),
        ("22:42", 22 * 60 + 42, False),
        ("Today at 8:15 AM", 8 * 60 + 15, True),
        ("Yesterday, 11:59 p.m.", 23 * 60 + 59, True),
        ("12 December 2026 10:42 PM", 22 * 60 + 42, True),
        ("December 12, 2026, 10:42 PM", 22 * 60 + 42, True),
        ("2026-12-12 22:42", 22 * 60 + 42, True),
        ("12/12/2026 10:42 pm", 22 * 60 + 42, True),
        ("Sun, Jan 25 at 4:41PM", 16 * 60 + 41, True),
        ("Fri, Feb 13 at 11:55 PM", 23 * 60 + 55, True),
        ("Monday 9:30 AM", 9 * 60 + 30, True),
        ("Today", None, True),
    ]:
        parsed = timestamps._parse_pure_timestamp(timestamps._prepare_text(raw))
        assert parsed, raw
        assert parsed["minute"] == minute, (raw, parsed)
        assert (parsed["day"] is not None) == day_known, (raw, parsed)

    # Whole messages and non-timestamps are not treated as pure timestamp labels.
    for raw in ("hello there", "I will call you at the office", "Received the package today", "Read 10:44 PM"):
        assert timestamps._parse_pure_timestamp(timestamps._prepare_text(raw)) is None, raw

    # Automatic order by timestamps (input is deliberately out of order).
    def image(index, name, stamps):
        return {"index": index, "filename": name, "timestamps": stamps}

    late = [{"text": "Today 11:00 PM", "day": 0, "minute": 1380, "kind": "datetime", "strong": True, "_pos": 0}]
    early = [{"text": "Today 9:00 AM", "day": 0, "minute": 540, "kind": "datetime", "strong": True, "_pos": 0}]
    mid = [{"text": "Today 2:00 PM", "day": 0, "minute": 840, "kind": "datetime", "strong": True, "_pos": 0}]
    plan = timestamps.plan_order([image(1, "late.png", late), image(2, "early.png", early), image(3, "mid.png", mid)])
    assert plan["method"] == "timestamps" and not plan["needs_order"]
    assert plan["order"] == [2, 3, 1] and plan["reordered"] is True, plan

    # Equal timestamp keys cannot resolve order; ask the user instead of guessing.
    same_a = [{"text": "Today", "day": 0, "minute": None, "kind": "date", "strong": True, "_pos": 0}]
    plan = timestamps.plan_order([image(1, "a.png", same_a), image(2, "b.png", same_a)])
    assert plan["needs_order"] is True and plan["method"] == "manual_required"

    # One missing timestamp -> ask the user, don't guess.
    plan = timestamps.plan_order([
        image(1, "late.png", late),
        image(2, "early.png", early),
        image(3, "none.png", []),
    ])
    assert plan["needs_order"] is True and plan["method"] == "manual_required"
    assert plan["order"] is None
    assert [i["has_timestamp"] for i in plan["images"]] == [True, True, False]

    # Manual mode trusts the supplied list order even without timestamps.
    plan = timestamps.plan_order([
        image(1, "b.png", []), image(2, "a.png", []),
    ], mode="manual")
    assert plan["method"] == "manual" and not plan["needs_order"]
    assert plan["order"] == [1, 2]

    # A single screenshot never needs an ordering step.
    plan = timestamps.plan_order([image(1, "only.png", [])])
    assert not plan["needs_order"] and plan["order"] == [1]

    # Time-only and date labels combine when a later full label exists.
    mixed = timestamps.summarize_timestamps([
        {"text": "Yesterday", "day": -1, "minute": None, "kind": "date", "strong": True, "_pos": 0},
        {"text": "Today 12:05 AM", "day": 0, "minute": 5, "kind": "datetime", "strong": True, "_pos": 1},
    ])
    assert mixed["start"] == "Yesterday" and mixed["end"] == "Today 12:05 AM"


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in tests:
        fn()
        print(f"PASS {fn.__name__}")
    print(f"\nAll {len(tests)} unit tests passed!")
