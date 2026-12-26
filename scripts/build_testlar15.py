#!/usr/bin/env python3
"""Build IELTS Full Mock Tests 21 and 22 from the source pack in TESTLAR/15.

(Mock 19 and 20 already exist, built from TESTLAR/14; the "test 19" and
"test 20" names below are the listening booklets' own titles.)

The pack holds two listening booklets ("test 19", "test 20") with their audio,
the reading passages for both sets, two Task 1 charts and two Task 2 prompts:

    Mock 21: test 19 listening + Day 22 P1 (Clarence Birdseye) +
             Day 24 P2 (invasive species) + Day 23 P3 (Asian space)
    Mock 22: test 20 listening + Day 27 P1 (A survivor's story) +
             Day 27 P2 (Ideal homes) + Day 25 P3 (Mapping the Mind)

None of the booklets carries an answer key: the listening answers were taken
from the recordings, the reading answers from the passages.  "test 1.mp3"
(320 kbps) is re-encoded to 128 kbps as listening21.mp3, and "test 2 list.mp3"
(already 128 kbps) is copied as listening22.mp3; the originals stay out of git
like the rest of the raw pack.

The reading PDFs have no blank lines between paragraphs, so each passage is
split before the opening words of its paragraphs, and the source's obvious
typos are corrected.
"""
from __future__ import annotations

import html
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_testlar13 import TFNG, YNNG, add, between, choose_two, clean, question  # noqa: E402


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "TESTLAR" / "15"
DATA = ROOT / "data" / "cambridge"
IMAGES = DATA / "images"
IDEAL_HOMES = SOURCE / "DAY 27 Passage 2 Ideal homes.pdf"


def pdf_text(name):
    return subprocess.check_output(
        ["pdftotext", "-layout", str(SOURCE / name), "-"], text=True
    ).replace("\f", "\n")


def fix(text, fixes):
    for wrong, right in fixes:
        assert wrong in text, wrong
        text = text.replace(wrong, right)
    return text


def split_before(text, starts):
    """Paragraphs of `text`, each beginning with one of `starts` in order."""
    out, pos = [], 0
    for start in starts[1:]:
        i = text.index(start, pos + 1)
        out.append(text[pos:i].strip())
        pos = i
    out.append(text[pos:].strip())
    assert text.startswith(starts[0]), starts[0]
    return out


def passage(title, raw, starts, fixes=(), subtitle=""):
    out = [f"<h2>{html.escape(title)}</h2>"]
    if subtitle:
        out.append(f"<p><em>{html.escape(subtitle)}</em></p>")
    for text in split_before(fix(clean(raw), fixes), starts):
        out.append(f"<p>{html.escape(text)}</p>")
    return "".join(out)


def lettered(title, raw, letters, fixes=(), subtitle=""):
    """Sections that start with their letter ("A " or "A. ") at the margin."""
    parts = re.split(rf"^\s*([{letters}])\.?\s+(?=[A-Z])", raw.strip(), flags=re.M)
    out = [f"<h2>{html.escape(title)}</h2>"]
    if subtitle:
        out.append(f"<p><em>{html.escape(subtitle)}</em></p>")
    bodies = fix("\n".join(clean(body) for body in parts[2::2]), fixes).split("\n")
    for letter, body in zip(parts[1::2], bodies):
        out.append(f"<p><strong>{letter}</strong>&nbsp;&nbsp;{html.escape(body)}</p>")
    expected = [chr(c) for c in range(ord(letters[0]), ord(letters[-1]) + 1)]
    assert parts[1::2] == expected, (title, parts[1::2])
    return "".join(out)


def letters(keys, texts):
    return list(zip(keys, texts))


# --------------------------------------------------------------------------
# Mock Test 21: test 19 + Birdseye / Invasive species / Asian space
# --------------------------------------------------------------------------

def listening21():
    qs = []
    add(qs, 1, [
        "a dining room with a good view of the ___",
        "a private garden for ___ and for the wedding ceremony",
        "room arranged with ___ tables",
        "table ___ included",
        "personalised printed ___",
        "a late-evening buffet with a choice of ___ and hot drinks",
        "Total cost of package: £___",
        "Can also recommend a ___ supplier (new company)",
        "Wedding coordinator: Sarah ___",
        "Date arranged for visit: ___ at 11.30 a.m.",
    ], ["city", "photos/photographs/photo", "round", "decorations/decoration", "menu/menus",
        "sandwiches", "5995/5,995/5 995", "cake", "Izzard",
        "15th October/15 October/October 15/October 15th/15th of October/15.10"],
        "[Wedding arrangements – Clarence House Hotel] Complete the notes. Write ONE WORD AND/OR A NUMBER for each answer.")

    info = letters("ABCDEFGHI", [
        "pure", "expensive", "perfumed", "best value for money", "imported",
        "made in the village", "popular overseas", "prize-winning", "coloured"])
    add(qs, 11, ["hand cream", "jam", "soaps", "candles", "ice cream", "shampoo"], "GBADHF",
        "What information does the tour guide give about each of the following products? Choose SIX answers from the box, A–I.",
        info, "matching")
    add(qs, 17, ["Wood", "China", "Wool", "Drinks"], "BHEG",
        "[The market] Label the map. Write the correct letter, A–H.",
        [(c, "") for c in "ABCDEFGH"], "matching")

    mcqs = [
        ("Jen states that Irene has recently", "C", [
            ("A", "finished planting the experiment"), ("B", "taken an extended break"),
            ("C", "spent a lot of time in the laboratory")]),
        ("What is Bill's attitude toward Kim?", "A", [
            ("A", "He is grateful for her contribution"), ("B", "He thinks she is stylish"),
            ("C", "He resents her avoiding lab work")]),
        ("Jen believes that their project", "B", [
            ("A", "would be easier for boys good at maths"), ("B", "would fail without Kim and Irene's input"),
            ("C", "is almost done because Kim has finished the data analysis")]),
        ("Bill and Jen are irritated with Linda because", "B", [
            ("A", "she is always late with her work"), ("B", "she fails to keep in touch enough"),
            ("C", "she thinks the project is an easy grade")]),
        ("Jen was asked to join the team because she", "B", [
            ("A", "is popular with everyone on the team"), ("B", "always reads all of her assignments"),
            ("C", "enjoys talking to Professor Cooper")]),
    ]
    for offset, (prompt, answer, choices) in enumerate(mcqs):
        prefix = "[Group Project] Choose the correct letter, A, B or C.\n" if offset == 0 else ""
        qs.append(question(21 + offset, prefix + prompt, answer, choices))
    sections = letters("ABCDEFG", [
        "Abstract", "Acknowledgements", "Bibliography", "Discussion",
        "Literature review", "Methodology", "Results"])
    add(qs, 26, ["Irene", "Kim", "Jen", "Bill", "Linda"], "FGECD",
        "Which section will each of the following group members write up? Choose FIVE answers from the box, A–G.",
        sections, "matching")

    add(qs, 31, [
        "___ transport was used for 60% of journeys",
        "Buses: problems – crowded and ___",
        "Cars were associated with ___",
        "high ___ on cars",
        "Result of pressure from motorists – new ___ in Australia in 1949",
        "Main streets were congested and ___ (and usually straight)",
        "Roads had more ___",
        "Car use affected the ___ between people",
        "New types of ___ were designed to attract motorists",
        "Less business in town centres because of introduction of ___",
    ], ["public", "uncomfortable", "freedom", "taxes/tax", "government", "polluted", "lanes",
        "relationships/relations", "advertisements/advertising/adverts/advertisement",
        "shopping malls/malls/shopping mall"],
        "[Impact of cars in Australia (1940s–1990s)] Complete the notes. Write NO MORE THAN TWO WORDS for each answer.")
    return qs


def listening21_notes():
    return {
        "1": """<p>Available date: 1st June</p>
<p><strong>The Oxford Suite has:</strong></p>
<ul><li>a dining room with a good view of the [[1]]</li>
<li>a private garden for [[2]] and for the wedding ceremony</li>
<li>an area suitable for dancing</li></ul>
<p><strong>The wedding package includes:</strong></p>
<ul><li>use of the Oxford Suite</li>
<li>a three-course meal
<ul><li>room arranged with [[3]] tables</li>
<li>table [[4]] included</li>
<li>white tablecloths and chairs</li>
<li>personalised printed [[5]]</li></ul></li>
<li>a late-evening buffet with a choice of [[6]] and hot drinks</li></ul>
<ul><li>Music: hotel will organise a band (not included in price)</li>
<li>Total cost of package: £[[7]]</li>
<li>Can also recommend a [[8]] supplier (new company)</li>
<li>Wedding coordinator: Sarah [[9]]</li>
<li>Date arranged for visit: [[10]] at 11.30 a.m.</li></ul>""",
        "31": """<p><strong>1940s</strong></p>
<ul><li>One person in eight owned a car</li>
<li>[[31]] transport was used for 60% of journeys</li>
<li>Buses: problems – crowded and [[32]]; advantage – affordable</li>
<li>Cars were associated with [[33]]</li>
<li>Problems of car ownership: cost; many spare parts were imported; restrictions on fuel; high [[34]] on cars</li>
<li>Result of pressure from motorists – new [[35]] in Australia in 1949</li></ul>
<p><strong>1960s</strong></p>
<ul><li>Cars were cheaper and more reliable</li>
<li>More people lived in the suburbs</li>
<li>Main streets were congested and [[36]] (and usually straight)</li>
<li>New streets were built with curves to make drivers slow down</li></ul>
<p><strong>1970s</strong></p>
<ul><li>Roads had more [[37]]</li>
<li>More commuters</li>
<li>Car use affected the [[38]] between people</li>
<li>New types of [[39]] were designed to attract motorists</li></ul>
<p><strong>1980s and 1990s</strong></p>
<ul><li>Less business in town centres because of introduction of [[40]]</li>
<li>Introduction of drive-in facilities, e.g. restaurants</li></ul>""",
    }


def reading21_content():
    birdseye = between(pdf_text("Day 22 Passage 1.pdf"),
                       "Clarence Birdseye and the Development of Frozen Food", "Questions 1 – 7")
    invasive = between(pdf_text("Day 24 Passage 2 invasive.pdf"),
                       "The impact of invasive species", "Questions 14-18")
    space = between(pdf_text("Day 23 P3.pdf"), "Asian space: return of an Asian invention", "Questions 33")
    return (
        passage("Clarence Birdseye and the Development of Frozen Food", birdseye, [
            "Born in 1886", "Within a few years", "However, the food in Labrador", "In the first decades",
            "Birdseye was also concerned", "Frozen food was still more", "In our current age",
            "In fact, while nutritionists",
        ])
        + lettered("The impact of invasive species", invasive, "A-H", [
            ("for lecal wildlife", "for local wildlife"),
            ("causetecological", "cause ecological"),
        ])
        + lettered("Asian space: return of an Asian invention", space, "A-F", [
            ("pulse rate temperature", "pulse rate, temperature"),
            ("allowing It repeatedly", "allowing it repeatedly"),
            ("worldrenowned", "world-renowned"),
        ])
    )


def reading21():
    qs = []
    add(qs, 1, [
        "he left ___ for financial reasons",
        "his work in Montana was a factor in finding the cause of a widespread ___",
        "he enjoyed the ___ of living in such a harsh environment",
        "While fishing with the Inuit, he made a ___ that could improve frozen food",
        "In the early 20th century, the quality of frozen food was so poor that even some ___ couldn't serve it",
        "Birdseye found that when food was flash-frozen, the ___ of the cells were kept intact",
        "Birdseye also created a new kind of ___ and glue for packaging",
    ], ["college", "disease", "challenge", "discovery", "prisons", "membranes", "ink"],
        "[Clarence Birdseye and the Frozen Food Industry] Complete the notes. Choose ONE WORD ONLY from the passage for each answer.")
    add(qs, 8, [
        "The public today has a positive view of frozen foods.",
        "Most North Atlantic fish are caught during the summer.",
        "Nutritionists and university scientists disagree about whether frozen food is beneficial.",
        "Produce can lose nutrients soon after being picked.",
        "Most produce that is going to be frozen is picked when it's perfectly ripe.",
        "Raspberries are among the best sources of vitamin C.",
    ], ["FALSE", "NOT GIVEN", "FALSE", "TRUE", "TRUE", "NOT GIVEN"],
        "Do the following statements agree with the information given in Reading Passage 1? Write TRUE, FALSE or NOT GIVEN.",
        TFNG)

    paragraphs = [(c, f"Paragraph {c}") for c in "ABCDEFGH"]
    add(qs, 14, [
        "a suggestion that people have moved numerous species across the globe throughout history",
        "an example of how an ecosystem can be damaged very rapidly",
        "a description of what can be done to restrict the spread of invasive species",
        "a reference to the lack of research on the effects of some invasive species",
        "a mention of a current lack of public awareness of the problem of invasive species",
        "that an introduced species may benefit a specific ecosystem",
    ], "CEHFGD",
        "[The impact of invasive species] Which paragraph contains the following information? Write the correct letter, A–H.",
        paragraphs, "matching")
    choose_two(qs, 20, "Choose TWO letters, A–E.\nWhich TWO reasons for the spread of invasive species are mentioned in the text?", "D/E", [
        ("A", "the wish to eliminate undesirable native species"),
        ("B", "the recent expansion of international trade in agricultural products"),
        ("C", "a lack of checks on some of the cargo on board ships"),
        ("D", "the deliberate release of non-native animals"),
        ("E", "an extension of their geographical range as a result of global warming"),
    ])
    choose_two(qs, 22, "Choose TWO letters, A–E.\nWhich TWO statements does the writer make about the water hyacinth?", "B/D", [
        ("A", "It is native to almost every region of the world."),
        ("B", "It was brought to North America in the late nineteenth century."),
        ("C", "Its beauty has led people to ignore the negative effects it has."),
        ("D", "Its spread has caused some practical problems in recent years."),
        ("E", "Scientists recommended its introduction to the USA."),
    ])
    add(qs, 24, [
        "Kudzu has reduced the ___ of certain areas in the south east of the USA.",
        "Some introduced species present a low level of threat if they remain within a small area and do not disturb the ___ of the surrounding ecosystem.",
        "The effect of invasive jellyfish in the Black Sea was greater than that of ___ from factories.",
    ], ["biodiversity", "equilibrium", "waste"],
        "Complete the sentences below. Choose ONE WORD ONLY from the passage for each answer.")

    headings = letters(["i", "ii", "iii", "iv", "v", "vi", "vii", "viii"], [
        "Asian need for new space technology",
        "Independence through the greater adaptability of satellites",
        "Ancient inventions linked to the future",
        "An early start but slow initial progress",
        "Non-technical factors affecting Asia's entry to the space age",
        "Application of rocket technology to warfare",
        "New and wide-ranging uses of space technology",
        "The difficulty of identifying types of satellites",
    ])
    add(qs, 27, [f"Section {c}" for c in "ABCDEF"], ["iii", "i", "vii", "iv", "ii", "v"],
        "[Asian space: return of an Asian invention] Choose the correct heading for each section from the list of headings.",
        headings, "matching")
    endings = letters("ABCDEFG", [
        "they are seeking plants with medicinal value",
        "they can take pictures of any area required",
        "they depend on what has happened in the past",
        "they do not take up a lot of space aboard rockets",
        "they have locations that are difficult to reach",
        "they help students with their studies",
        "they suffer from such things as forest fires",
    ])
    add(qs, 33, [
        "Southeast Asian countries wish to photograph vegetation from above because",
        "Asian countries are interested in advances in medical treatment using satellite technology because",
        "Satellites in polar orbits are useful for mapping because",
        "Management practices are not universally adaptable because",
    ], "GEBC", "Complete each sentence with the correct ending, A–G.", endings, "matching")
    add(qs, 37, [
        "In 500 BC rockets were used in battle in China.",
        "The distance between satellites and antennas on Earth can be used to detect movement in the Earth's crust.",
        "Distance education has increased literacy levels in Asia.",
        "Commercial competition prevents technological innovation spreading.",
    ], ["FALSE", "TRUE", "NOT GIVEN", "FALSE"],
        "Do the following statements agree with the information given in Reading Passage 3? Write TRUE, FALSE or NOT GIVEN.",
        TFNG)
    return qs


def reading21_notes():
    return {
        "1": """<p><strong>Early adventures</strong></p>
<ul><li>Birdseye grew up hunting and selling animals</li>
<li>he left [[1]] for financial reasons</li>
<li>his work in Montana was a factor in finding the cause of a widespread [[2]]</li>
<li>he moved to Labrador, where he bought furs for a New York company</li>
<li>he enjoyed the [[3]] of living in such a harsh environment</li></ul>
<p><strong>A better way to freeze food</strong></p>
<ul><li>Birdseye realised that the process of freezing and thawing food changed its taste and texture</li>
<li>While fishing with the Inuit, he made a [[4]] that could improve frozen food</li>
<li>In the early 20th century, the quality of frozen food was so poor that even some [[5]] couldn't serve it</li>
<li>Birdseye found that when food was flash-frozen, the [[6]] of the cells were kept intact</li>
<li>Taking out bones from whole fish minimised the air content of the packaging</li>
<li>Birdseye also created a new kind of [[7]] and glue for packaging</li>
<li>Because supermarkets and kitchens lacked freezers, frozen food was not part of the typical American diet before the late 1940s</li></ul>""",
        "24": """<div class="pdf-summary summary-sentences">
<p>Kudzu has reduced the [[24]] of certain areas in the south east of the USA.</p>
<p>Some introduced species present a low level of threat if they remain within a small area and do not disturb the [[25]] of the surrounding ecosystem.</p>
<p>The effect of invasive jellyfish in the Black Sea was greater than that of [[26]] from factories.</p>
</div>""",
    }


# --------------------------------------------------------------------------
# Mock Test 22: test 20 + A survivor's story / Ideal homes / Mapping the Mind
# --------------------------------------------------------------------------

def listening22():
    qs = []
    add(qs, 1, [
        "Location: ___ Island",
        "Start date: ___",
        "Vacancy 1: Calypso Bistro – working as a ___",
        "Vacancy 2: Guest Liaison – must be able to ___",
        "Vacancy 3: Activities staff – need experience with ___",
        "Vacancy 4: In reception – must be able to ___",
        "For all jobs, there is free ___",
        "___ are provided",
        "Interview to be held on ___ at 2 p.m.",
        "bring a CV and a ___",
    ], ["Jamieson", "11th July/11 July/July 11/July 11th/11th of July/11.07", "waiter", "sing",
        "children", "drive", "transport", "meals", "Thursday", "photo/photograph"],
        "[Holiday Job] Complete the notes. Write ONE WORD AND/OR A NUMBER for each answer.")

    mcqs = [
        ("The walk is organised specifically for", "B", [
            ("A", "extremely fit people"), ("B", "parents with their children"),
            ("C", "tourists unfamiliar with the local area")]),
        ("The maximum number of people on the walk will be", "C", [("A", "220"), ("B", "250"), ("C", "280")]),
        ("The organisers will stop walkers taking part if they", "B", [
            ("A", "arrive without a waterproof coat"), ("B", "are causing a lot of trouble"),
            ("C", "are unable to answer basic safety questions")]),
        ("The walk was cancelled two years previously because of", "C", [
            ("A", "illness in the organising team"), ("B", "very stormy weather"),
            ("C", "problems getting people to help")]),
        ("Badges can be obtained", "A", [
            ("A", "only when they have been ordered before the walk"),
            ("B", "immediately people have completed the whole walk"),
            ("C", "one week after the walk has finished")]),
    ]
    for offset, (prompt, answer, choices) in enumerate(mcqs):
        prefix = "[The Tavy Point Walk] Choose the correct letter, A, B or C.\n" if offset == 0 else ""
        qs.append(question(11 + offset, prefix + prompt, answer, choices))
    advice = [("A", "Walkers are advised to have this"), ("B", "Walkers can have this, if they wish"),
              ("C", "Walkers are advised NOT to have this")]
    add(qs, 16, ["a pair of thick trousers", "a mobile phone", "a torch", "something to drink", "a rucksack"],
        "CBCBA", "What advice does Peter give about the following objects? Write the correct letter, A, B or C.",
        advice, "matching")

    comments = letters("ABCDEFGH", [
        "information is not freely accessible", "too detailed for their purposes",
        "contains a useful tool for users", "convenient format", "up-to-date information",
        "difficult to navigate", "some information is missing", "useful historical information"])
    add(qs, 21, ["National Geographic", "United Nations", "Energy Information Administration",
                 "British Petroleum", "Central Intelligence Agency", "World Bank"], "CAGBEH",
        "What do the students say about each of the following websites? Choose SIX answers from the box, A–H.",
        comments, "matching")
    choose_two(qs, 27, "Choose TWO letters, A–E.\nWhich TWO decisions do the students reach about the subject matter of their assignment?", "B/D", [
        ("A", "They will keep the assessment criteria in mind."),
        ("B", "They will limit the scale of their investigation."),
        ("C", "They will select countries from all over the world."),
        ("D", "They will collect data about two groups of countries."),
        ("E", "They will find figures for wind and nuclear power."),
    ])
    choose_two(qs, 29, "Choose TWO letters, A–E.\nWhich TWO tasks will Charley be responsible for?", "B/E", [
        ("A", "reviewing the final draft"), ("B", "collecting basic figures"),
        ("C", "producing the graphics"), ("D", "processing the raw data"),
        ("E", "drafting the written sections"),
    ])

    add(qs, 31, [
        "Comment on the ___ of the monument",
        "___ significance",
        "Illustrate assignment with: ___",
        "The ___ of any particular style on the design",
        "The ___ used in construction",
        "Specialist ___ required",
        "the ___ for building the monument",
        "the monument's ___ effect on members of the public",
        "how well the monument suits its ___",
        "Credit given for good ___",
    ], ["success", "social", "plans", "influence", "materials", "skills", "reason/reasons",
        "emotional", "environment", "analysis"],
        "[Public Monument Assignment] Complete the notes. Write ONE WORD ONLY for each answer.")
    return qs


def listening22_notes():
    return {
        "1": """<p><strong>Location</strong></p>
<ul><li>[[1]] Island</li></ul>
<p><strong>Start date</strong></p>
<ul><li>[[2]]</li></ul>
<p><strong>Available jobs</strong></p>
<ul><li>Vacancy 1: Calypso Bistro – working as a [[3]]; no experience needed</li>
<li>Vacancy 2: Guest Liaison – must be able to [[4]]</li>
<li>Vacancy 3: Activities staff – help with games and water sports; need experience with [[5]]</li>
<li>Vacancy 4: In reception – as a porter; must be able to [[6]]</li></ul>
<p><strong>Benefits</strong></p>
<ul><li>For all jobs, there is free [[7]]</li>
<li>[[8]] are provided</li></ul>
<p><strong>Interview</strong></p>
<ul><li>to be held on [[9]] at 2 p.m.</li>
<li>bring a CV and a [[10]]</li></ul>""",
        "31": """<p><strong>Section one</strong></p>
<ul><li>First, identify the monument and justify your choice</li>
<li>Comment on the [[31]] of the monument</li>
<li>Add information about its: geographical location; [[32]] significance; historical context</li>
<li>Illustrate assignment with: [[33]]; photos (with captions)</li>
<li>End with: record of architect's achievements</li></ul>
<p><strong>Section two: Design and construction</strong></p>
<ul><li>The [[34]] of any particular style on the design</li>
<li>The [[35]] used in construction</li>
<li>Specialist [[36]] required</li></ul>
<p><strong>Section three: Assessment of design</strong></p>
<ul><li>Content should include: personal assessment; results of your survey</li>
<li>Use personal assessment and survey to consider:
<ul><li>the [[37]] for building the monument</li>
<li>the monument's [[38]] effect on members of the public</li>
<li>how well the monument suits its [[39]]</li></ul></li></ul>
<p><strong>Remember!</strong> Credit given for good [[40]]</p>""",
    }


def reading22_content(ideal_homes):
    survivor = between(pdf_text("Day 27 Passage 1  survivor's story.pdf"), "A survivor's story", "Questions 1 - 7")
    survivor = survivor.split("As an island country", 1)
    mind = between(pdf_text("Day 25 Passage 3 mind.pdf"),
                   "Dr Simon Hanson revies Rita Carter’s book Mapping the Mind", "Questions 27-32")
    return (
        passage("A survivor's story", "As an island country" + survivor[1], [
            "As an island country", "Speckled dark brown", "Moreporks nest in tree hollows",
            "By day, moreporks sleep", "Moreporks have proved", "Although moreporks are still",
            "The New Zealand Department of Conservation is taking", "At dusk",
        ], [
            ("the laughing owl'. named", "the 'laughing owl', named"),
            ("yearsthereafter", "years thereafter"),
            ("owl. the morepork. and", "owl, the morepork, and"),
            ("Its demise caused", "Its demise was caused"),
            ("non- native", "non-native"),
            ("They also take mall birds", "They also take small birds"),
            ("roots, in the wild, moreporks", "roots. In the wild, moreporks"),
            ("around 35 days", "around 35 days."),
            ("toother", "to other"),
            ("territory, lts Maori", "territory. Its Maori"),
            ("cry. in the tradition", "cry. In the tradition"),
            ("common \"ruru' call", "common 'ruru' call"),
        ], subtitle="One native bird in New Zealand that has managed to survive the introduction of non-native species")
        + ideal_homes
        + passage("Mapping the Mind", mind, [
            "The often used phrase", "In its most basic form", "In spite of the title", "While the art requires",
            "By presenting neuroscience", "One of my favorite features", "From our unique place",
        ], [
            ("we rly on", "we rely on"),
            ("explore or inner", "explore our inner"),
            ("it really exist?", "it really exists?"),
            ("changing al of this", "changing all of this"),
            ("of the boo is", "of the book is"),
            ("illustrated how", "illustrate how"),
            ("for use in lecturers", "for use in lectures"),
            ("understandour own heads", "understand – our own heads"),
            ("unique place history", "unique place in history"),
        ], subtitle="Dr Simon Hanson reviews Rita Carter's book Mapping the Mind")
    )


def reading22(ideal_homes_questions):
    qs = []
    add(qs, 1, [
        "Early European settlers made detailed studies of the morepork.",
        "The Polynesian rat had a negative effect on the number of laughing owls.",
        "The laughing owl was larger than the morepork.",
        "Rats pose a risk to young moreporks.",
        "The New Zealand Department of Conservation is hoping to limit the population of moreporks.",
        "Other bird species are frightened away when they hear the morepork's cry.",
        "In Maori tradition, the low call of the morepork had negative associations.",
    ], ["NOT GIVEN", "FALSE", "TRUE", "TRUE", "FALSE", "NOT GIVEN", "FALSE"],
        "[A survivor's story] Do the following statements agree with the information given in Reading Passage 1? Write TRUE, FALSE or NOT GIVEN.",
        TFNG)
    add(qs, 8, [
        "approximately ___ in length",
        "nests in trees, plants or spaces in roots and ___",
        "transports its prey using its ___",
        "can be chased away by other birds during the ___",
        "attacked ___ that had been introduced to Motuora island",
        "may be exposed to ___ in their prey",
    ], ["29 centimeters/29 centimetres/29 cm/29cm/29", "rocks", "bill", "day", "plovers", "poison"],
        "[The Morepork] Complete the notes. Choose ONE WORD AND/OR A NUMBER from the passage for each answer.")

    qs.extend(ideal_homes_questions)

    add(qs, 27, [
        "Our sense of what is real is independent of what we can see.",
        "The ego must exist because its reaction can be felt.",
        "The illustrations in Mapping the Mind are in vibrant colours.",
        "People prefer to learn facts that are presented visually.",
        "Mapping the Mind is primarily a decorative book.",
        "Mapping the Mind leaves the readers to interpret the facts it presents.",
    ], ["NO", "YES", "NOT GIVEN", "YES", "NO", "YES"],
        "[Mapping the Mind] Do the following statements agree with the claims of the writer in Reading Passage 3? Write YES, NO or NOT GIVEN.",
        YNNG)
    mcqs = [
        ("According to the writer, Carter's background in journalism means that", "C", [
            ("A", "she has easy access to relevant sources."), ("B", "she cannot explain complex medical ideas."),
            ("C", "her writing style maintains the reader's interest."),
            ("D", "her presentation of information is more suited to newspapers.")]),
        ("When discussing how the brain works in controlling anger, Carter", "B", [
            ("A", "gives guidance to parents of young children."), ("B", "uses examples readers can relate to."),
            ("C", "admires the control shown by adults."), ("D", "criticises the behaviour of children.")]),
        ("The writer feels that the way neuroscience is presented in Mapping the Mind", "D", [
            ("A", "will not give readers any new information."), ("B", "could make readers doubt scientific claims."),
            ("C", "will encourage more people to study neuroscience."),
            ("D", "will appeal to readers with no knowledge of the topic.")]),
        ("The writer especially likes the optical illusions in Mapping the Mind because they", "A", [
            ("A", "help people relate to the topic."), ("B", "are a long-standing scientific mystery."),
            ("C", "can teach us about the function of the eye."),
            ("D", "have never appeared in books about the brain before.")]),
        ("The writer says that Mapping the Mind operates as a 'kiosk map' because", "A", [
            ("A", "it reveals our current position in terms of our knowledge of the brain."),
            ("B", "the reader can become lost in other textbooks about the brain."),
            ("C", "it describes specific areas of the brain such as the neo-cortex."),
            ("D", "its illustrations are particularly clear and accurate.")]),
    ]
    for offset, (prompt, answer, choices) in enumerate(mcqs):
        prefix = "Choose the correct letter, A, B, C or D.\n" if offset == 0 else ""
        qs.append(question(33 + offset, prefix + prompt, answer, choices))
    endings = letters("ABCDEFG", [
        "makes a background in science essential for comprehension",
        "adds academic integrity to a popular approach",
        "is not helpful for checking particular data about the brain",
        "bores and confuses people",
        "generates more interest in the field of study and promotes research",
        "solves the difficulty of people's negative reactions to technical language",
        "has no clear purpose",
    ])
    add(qs, 38, [
        "A book that uses terms such as 'anterior cingulate cortex'",
        "The use of three-dimensional illustrations in the book",
        "The inclusion of essays by research scientists in Mapping the Mind",
    ], "DFB", "Complete each sentence with the correct ending, A–G.", endings, "matching")
    return qs


def reading22_notes():
    return {
        "8": """<p><strong>Appearance</strong></p>
<ul><li>approximately [[8]] in length</li>
<li>feathers with fringes to enable quiet flight</li></ul>
<p><strong>Nesting</strong></p>
<ul><li>nests in trees, plants or spaces in roots and [[9]]</li>
<li>after about 35 days, baby moreporks are capable of leaving the nest</li></ul>
<p><strong>Hunting</strong></p>
<ul><li>transports its prey using its [[10]]</li>
<li>can be chased away by other birds during the [[11]]</li>
<li>attacked [[12]] that had been introduced to Motuora island</li></ul>
<p><strong>Threats</strong></p>
<ul><li>may be exposed to [[13]] in their prey</li></ul>""",
    }


def ideal_homes():
    """Reading Passage 2 of Mock 22: (content HTML, questions 14-26, notes)."""
    raw = between(pdf_text(IDEAL_HOMES.name), "New ideas and some old ones", "Questions 14 - 18")
    raw = raw.replace("lOMoARcPSD|37665826", "")  # document-site watermark
    content = lettered("Ideal Homes", raw, "A-K", [
        ("5'C hotter", "5°C hotter"),
        ("moder insanity", "modern insanity"),
        ("by 3'C", "by 3°C"),
        ("by SUS 170 million", "by US$170 million"),
        ("air- conditioning systems", "air-conditioning systems"),
        ("in modem buildings", "in modern buildings"),
        ("building design, Meny buildings", "building design. Many buildings"),
        ("sucha8 stone", "such as stone"),
        ("palm-tree fronds, The buildings", "palm-tree fronds. The buildings"),
        ("museum piece. But there are exceptions, Jordan", "museum pieces. But there are exceptions. Jordan"),
        ("desert cold in winter", "desert cold in winter."),
        ("one such material: As the Dutch", "one such material. As the Dutch"),
        ("version, brick, Clay blocks", "version, brick. Clay blocks"),
        ("ordinary brick Moreover", "ordinary brick. Moreover"),
        ("is an example, In 1983", "is an example. In 1983"),
        ("to loge no more than60 kilowatt- hours per square more over the year To meet",
         "to lose no more than 60 kilowatt-hours per square metre over the year. To meet"),
        ("let in invisible light", "let in visible light"),
        ("400,000people", "400,000 people"),
        ("double- glazed", "double-glazed"),
        ("perfect design,' says Davis", "perfect design,\" says Davis"),
    ], subtitle="New ideas and some old ones")

    qs = []
    add(qs, 14, [
        "reasons why a particular construction material is advantageous",
        "an example of a construction design which benefits domestic interaction",
        "a description of a house that is ventilated from below",
        "an example of self-sufficient energy supply",
        "suggested methods of reducing temperatures in a city",
    ], "GEAJC",
        "[Ideal Homes] Which paragraph contains the following information? Write the correct letter, A–K.",
        [(c, f"Paragraph {c}") for c in "ABCDEFGHIJK"], "matching")
    ideas = letters("ABCDEFG", [
        "The choice of a certain construction material can have a socio-economic impact.",
        "Throughout the world, people are rejecting traditional housing design in order to appear modern.",
        "Houses should not only meet people's physical needs but also their social and psychological needs.",
        "Traditional knowledge can be superior to modern knowledge.",
        "There is an innovation that can save costs on both air-conditioning and heating.",
        "Solar energy can meet the energy needs of people living in villages in developing countries.",
        "There is a very simple solution that can save on the cost of air-conditioning.",
    ])
    add(qs, 19, ["Muhammad Peter Davis", "Arthur Rosenfeld", "R van der Ley", "Amory Lovins"], "DGAE",
        "Match each person with the correct idea, A–G.", ideas, "matching")
    add(qs, 23, [
        "The air temperature in modern Malaysian houses is lower than the air temperature outside.",
        "The construction industry is more to blame than transport for global warming.",
        "The use of wind towers for cooling is widespread in the Middle East today.",
        "The 'super-windows' promoted by Amory Lovins can be installed at low cost.",
    ], ["FALSE", "TRUE", "FALSE", "NOT GIVEN"],
        "Do the following statements agree with the information given in Reading Passage 2? Write TRUE, FALSE or NOT GIVEN.",
        TFNG)
    return content, qs, {}


# --------------------------------------------------------------------------

def make_exam(number, listening, listening_notes, content, reading, reading_notes,
              task1, task2, question_images=None):
    listen = {
        "title": "Listening", "section_type": "listening", "order": 1, "duration_minutes": 40,
        "audio_file": f"../../TESTLAR/15/listening{number}.mp3", "notes": listening_notes, "content": "",
        "questions": listening,
    }
    if question_images:
        listen["question_images"] = question_images
    return {
        "title": f"IELTS Full Mock Test {number}",
        "description": "To‘liq IELTS Academic mock test: Listening, Reading va Writing.",
        "exam_type": "mock", "price": 0, "duration_minutes": 170, "is_active": True,
        "sections": [
            listen,
            {"title": "Reading", "section_type": "reading", "order": 2, "duration_minutes": 60,
             "notes": reading_notes, "content": content, "questions": reading},
            {"title": "Writing", "section_type": "writing", "order": 3, "duration_minutes": 60,
             "image": f"images/mock_test_{number}_task1.jpg", "content": "", "questions": [
                 question(1, task1, "", kind="writing_task", word_limit=150),
                 question(2, task2, "", kind="writing_task", word_limit=250),
             ]},
        ],
    }


def write(number, exam):
    for section in exam["sections"][:2]:
        orders = [q["order"] for q in section["questions"]]
        assert orders == list(range(1, 41)), (number, section["title"], orders)
    (DATA / f"ielts_full_mock_test_{number}.json").write_text(
        json.dumps(exam, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    from PIL import Image

    IMAGES.mkdir(parents=True, exist_ok=True)
    # Keep only the charts: the task text above them is the question itself.
    Image.open(SOURCE / "photo_2026-12-26_22-52-40.jpg").convert("RGB").crop((30, 378, 1224, 1192)).save(
        IMAGES / "mock_test_21_task1.jpg", quality=90)
    Image.open(SOURCE / "photo_2026-12-26_22-52-55.jpg").convert("RGB").crop((0, 212, 1147, 817)).save(
        IMAGES / "mock_test_22_task1.jpg", quality=90)
    # The market map (Listening Q17-20) is the only picture in the test 19 booklet.
    subprocess.run(["pdfimages", "-j", "-f", "2", "-l", "2", str(SOURCE / "test 19 Listening.pdf"),
                    str(IMAGES / "mock_test_21_market")], check=True)
    pages = sorted(IMAGES.glob("mock_test_21_market-*.jpg"), key=lambda p: p.stat().st_size)
    pages[-1].rename(IMAGES / "mock_test_21_market_map.jpg")
    for extra in pages[:-1]:
        extra.unlink()

    write(21, make_exam(
        21, listening21(), listening21_notes(), reading21_content(), reading21(), reading21_notes(),
        "The graph below shows the production of three forest industry products in a European country, namely timber, pulp, and paper, from 1980 to 2000. Summarise the information by selecting and reporting the main features, and make comparisons where relevant.",
        "In some countries the average weight of people is increasing and their levels of health and fitness are decreasing. What do you think are the causes of these problems and what measures could be taken to solve them?",
        {"17": "images/mock_test_21_market_map.jpg"},
    ))

    if not IDEAL_HOMES.exists():
        print(f"Mock 22 skipped: {IDEAL_HOMES.relative_to(ROOT)} is missing.")
        return
    homes_content, homes_questions, homes_notes = ideal_homes()
    write(22, make_exam(
        22, listening22(), listening22_notes(), reading22_content(homes_content),
        reading22(homes_questions), {**reading22_notes(), **homes_notes},
        "The graph below gives information about U.S. government spending on research between 1980 and 2008. Summarise the information by selecting and reporting the main features, and make comparisons where relevant.",
        "In the future all cars, buses and trucks will be driverless. The only people travelling inside these vehicles will be passengers. Do you think the advantages of driverless vehicles outweigh the disadvantages?",
    ))


if __name__ == "__main__":
    main()
