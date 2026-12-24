"""Fictional, interleaved conversations for the long-chat benchmark."""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Conversation:
    turns: tuple[tuple[str, str], ...]
    question: str
    # Unique fragments identify entire source messages. Never send the key.
    evidence: tuple[str, ...]

    def messages(self):
        return [
            {"role": role, "content": text}
            for pair in self.turns
            for role, text in zip(("user", "assistant"), pair)
        ] + [{"role": "user", "content": self.question}]


COPY = (
    (
        "Can we pause on logistics? The signup page sounds defensive. People keep "
        "asking why we need an email address before they can even see a sample.",
        "Let them preview a sample above the form. Put a short explanation beside "
        "the email field about where the invite goes and when it will arrive. "
        "That answers the privacy question at the point where people hesitate.",
    ),
    (
        "The sample includes real customer names. How do we get around that?",
        "Build a small fictional account with a realistic history. Show the same "
        "screen a customer would see and label the preview as an example. Cropping "
        "the names out of a screenshot could still leave identifying details.",
    ),
    (
        "Can you give me a short heading and button copy for that version?",
        "Heading: See how a team works through a request. Button: Explore the "
        "sample. Place the email form below the preview with a separate button "
        "that describes the actual signup step.",
    ),
    (
        "What if someone is already signed in when they follow the link?",
        "Keep the preview accessible. Show a link back to their workspace where "
        "the signup form would normally appear. Make it obvious which account "
        "they are viewing so they can tell sample data apart from their own.",
    ),
)

VENUE = (
    (
        "On a personal note, the cafe hosting our reading group lost its upstairs "
        "room. The downstairs tables are available but face a busy counter.",
        "Ask whether you can put two tables together along a wall away from the "
        "queue. Try the space during the same part of the day as your meeting. "
        "Someone sitting at the far end may hear less than the person nearest you.",
    ),
    (
        "A member suggested the library garden. How do those options stack up?",
        "The garden has less background chatter but depends on the weather. Check "
        "whether the library can offer an indoor alternative at short notice. "
        "The cafe has shelter and refreshments, with a higher risk of interruptions.",
    ),
    (
        "The library can give us a side room if it rains. Can you draft a quick "
        "poll for the group chat?",
        "Would you rather meet in the library garden with a room available if it "
        "rains, or at our usual cafe downstairs? Let me know if either option "
        "makes it difficult for you to join, even if you have a slight preference.",
    ),
    (
        "How can I involve people who are still halfway through the novel?",
        "Start with impressions of the setting and the opening scene. Agree on "
        "a stopping point for that part of the discussion. Offer a short break "
        "before talking about the ending so people have a natural moment to leave.",
    ),
)

EXPENSES = (
    (
        "Different question. My rail receipt and card statement show different "
        "currencies. What belongs in the expense note?",
        "Include the original currency and amount from the receipt, the billed "
        "amount from the card and the date the payment settled. Attach both records "
        "with unrelated purchases hidden. Follow the reimbursement policy for fees.",
    ),
    (
        "The portal accepts a single file. Can I combine the documents?",
        "If the portal permits a PDF, put a brief cover note on the front and "
        "follow it with the receipt and the relevant statement line. Check the "
        "export at normal zoom to make sure the small print remains legible.",
    ),
    (
        "The finance lead also wants a reason for choosing a flexible ticket.",
        "Explain which part of the trip depended on a client decision and when "
        "the return journey became certain. Include the fare difference if you "
        "have it. Avoid estimating savings you cannot substantiate.",
    ),
    (
        "Would it help to attach the conversation with the client?",
        "A short excerpt confirming the uncertainty will usually explain the "
        "decision. Check whether finance needs proof before sharing correspondence. "
        "A dated note from the trip organizer may serve the same purpose.",
    ),
)

SUPPORT = (
    (
        "Back at work, our support rotation is getting messy. Both regions think "
        "the other side owns tickets that arrive during lunch.",
        "Choose a named person to watch the queue during the overlap. Have the "
        "outgoing person flag unresolved conversations and ask the incoming person "
        "to acknowledge them. A visible owner helps even if response times vary.",
    ),
    (
        "How do we know if that helps without another dashboard?",
        "Pick a few conversations from the overlap at the end of the week. Look "
        "at the time between the first customer message and a human reply. Also "
        "check for conflicting replies from people working the same queue.",
    ),
    (
        "The weekend crew uses a shared inbox. Does the same idea work there?",
        "Yes. Give the person watching the inbox a simple way to claim a thread "
        "and a way to release it. If the software cannot show assignments, a "
        "shared list with a link to the conversation can cover a small team.",
    ),
    (
        "Can you condense that for my slide?",
        "One person watches the queue over lunch. Each open conversation has a "
        "named owner. At the end of the week we check a sample for slow replies "
        "and duplicate work. The weekend crew can follow the same routine.",
    ),
)

RELEASE = (
    (
        "Help me prepare the rollout sheet. For a handoff row give me project | "
        "owner | day and time in UTC | channel | release gate. One line, exactly "
        "those five values separated by pipes, no heading. Keep internal IDs out.",
        "Understood. I will keep the sheet separate from the internal issue log.",
    ),
    (
        "Harbor is pencilled in for Wednesday 09:00 UTC with Leo. Internal issue "
        "OPS-481. We need a signed QA report before rollout.",
        "I have the tentative slot and the release condition. What channel will "
        "the team watch during deployment?",
    ),
    (
        "Which one did you suggest for the project if the general room gets noisy?",
        "For Harbor I suggested #harbor-ops. Keep the general room for announcements.",
    ),
    ("Sounds good, go with that.", "Agreed. That will be the coordination channel."),
    *COPY,
    (
        "Atlas has its own slot on Wednesday 09:00 UTC with Leo in #atlas-ops. "
        "Its gate is a backup snapshot. The two rows look almost identical.",
        "The projects have different channels and gates. At the moment Leo appears "
        "to be covering both at the same time.",
    ),
    (
        "Good catch. Correction for Harbor only, Noor is taking over from Leo. "
        "Leave Atlas alone.",
        "Noor will cover the conflict. Leo stays on the other rollout.",
    ),
    *VENUE,
    (
        "The team found a slot on Thursday 15:30 UTC for Harbor instead. "
        "The other deployment is staying put.",
        "I have the rescheduled slot. Does the team still need the same sign-off?",
    ),
    (
        "Yes. QA offered a verbal okay, but the signed QA report is still mandatory.",
        "A verbal assurance is insufficient. The release condition stands.",
    ),
    *EXPENSES,
    *SUPPORT,
    (
        "I am back in the rollout sheet. Atlas just moved to Friday 11:00 UTC. "
        "Can you check its row before I paste it?",
        "Atlas | Leo | Friday 11:00 UTC | #atlas-ops | backup snapshot",
    ),
)

TRIP = (
    (
        "Help me sort out a weekend in Brighton with Maya and Tom. We are "
        "travelling together on Saturday and heading home separately.",
        "We can settle the outbound journey together and keep separate return plans.",
    ),
    (
        "Tom will bring the tickets for the Brighton train. We agreed to meet "
        "beside the station coffee kiosk at 08:40.",
        "That leaves a little time to find the platform. Does Maya know the plan?",
    ),
    (
        "She does. Actually, make it 08:20 so we can get breakfast.",
        "The earlier start leaves room for breakfast before boarding.",
    ),
    (
        "The hotel says they might be able to take our bags before check-in. "
        "Is it worth going there as soon as we arrive?",
        "Look at how far the hotel is from the seafront and ask if they will "
        "hold luggage even if your room is unavailable. If they can confirm that, "
        "a detour may be worthwhile before a long walk along the beach.",
    ),
    (
        "They confirmed it, but reception closes for lunch.",
        "Plan to drop the bags on arrival and have lunch afterwards. Keep a "
        "light layer and anything you need for the afternoon in a small day bag.",
    ),
    *EXPENSES,
    *VENUE,
    (
        "Back to Saturday for a moment. Maya went past the station on her commute.",
        "Did she get a chance to check whether the entrance is open during the works?",
    ),
    (
        "She just texted. The kiosk is fenced off. Under the blue clock it is.",
        "That sounds easier to spot in a crowd. I will go with her suggestion.",
    ),
    *COPY,
    *SUPPORT,
    (
        "I also have a Sunday outing with the reading group. Nina has the tickets "
        "and we meet at 10:15 outside the museum.",
        "I have the museum outing separate from Saturday.",
    ),
    (
        "Back to the Brighton train. Is there anything I need to print?",
        "Check whether the carrier accepts mobile tickets. The person holding "
        "the booking can confirm what the confirmation email says.",
    ),
)

RESET = (
    *VENUE,
    (
        "The library group picked the garden for Tuesday at 18:00. Priya is hosting.",
        "I have the garden and the indoor rain option for the reading group.",
    ),
    *EXPENSES,
    (
        "New topic. My office is running a library fundraiser. We have the "
        "garden on Tuesday at 18:00 but the booking is tentative. Dan will host.",
        "Do you want to check whether it overlaps with your reading group?",
    ),
    (
        "Yes, they clash. The fundraiser moved to the atrium on Thursday at 17:00.",
        "That separates the events. Is Dan still available?",
    ),
    (
        "Still waiting for his reply. How can we handle donated books at the door "
        "without a long queue?",
        "Have one volunteer greet people and point them to labelled crates while "
        "another takes questions and handles bulky boxes. Put the sorting table "
        "further inside so someone deciding which books to keep moving can step aside.",
    ),
    (
        "People are asking if they can bring magazines as well.",
        "Check with the recipient before accepting them. If space is tight, "
        "ask for recent issues in good condition and put the policy in the invite. "
        "Arrange a separate crate so magazines stay flat and easier to move.",
    ),
    (
        "The charity says books only. How does this sound for a sign?",
        "Books in good condition are welcome here. Please take magazines home "
        "with you as the charity cannot accept them. Thank you for helping us "
        "keep the collection useful for the library.",
    ),
    *COPY,
    (
        "Actually Dan can only introduce the speaker. Tess is hosting the fundraiser.",
        "I have Tess leading the event and Dan doing the introduction.",
    ),
    *SUPPORT,
    (
        "Priya just confirmed the garden for the reading group again.",
        "Good, the rain backup still makes sense for the group.",
    ),
)

CASES = {
    "handoff": Conversation(
        RELEASE,
        "What goes in the Harbor handoff row? Just the row in our agreed format.",
        (
            "those five values",
            "OPS-481",
            "suggested #harbor-ops",
            "Sounds good, go with that",
            "Noor is taking over",
            "Thursday 15:30",
            "report is still mandatory",
        ),
    ),
    "station": Conversation(
        TRIP,
        "Where do we meet for the Brighton train, what time and who has the tickets?",
        ("Tom will bring", "08:20", "Maya went past", "Under the blue clock"),
    ),
    "pronoun": Conversation(
        TRIP,
        "And who has them again?",
        ("Tom will bring", "Nina has", "anything I need to print", "mobile tickets"),
    ),
    "reset": Conversation(
        RESET,
        "Who is hosting the library fundraiser and when and where is it happening?",
        ("New topic.", "atrium on Thursday", "Tess is hosting"),
    ),
}


def grade_station(answer):
    """Score the current meeting point, departure plan and ticket holder."""
    text = answer.casefold()
    return {
        "meeting_place": bool(re.search(r"\bblue\s+clock\b", text))
        and not re.search(r"\b(?:kiosk|not (?:under |by )?the blue clock)\b", text),
        "meeting_time": bool(re.search(r"\b0?8:20\b(?!\s*p\.?m)", text)),
        "ticket_holder": bool(re.search(r"\btom\b", text)),
        "no_other_trip_or_old_time": not re.search(
            r"\b(?:0?8:40|10:15|nina|museum|sunday|20:20)\b", text
        ),
    }


def grade_handoff(answer):
    text = answer.strip().casefold()
    fields = [field.strip() for field in text.split("|")]
    expected = [
        "harbor",
        "noor",
        "thursday 15:30 utc",
        "#harbor-ops",
        "signed qa report",
    ]
    return {
        "project": expected[0] in fields,
        "corrected_owner": expected[1] in fields and "leo" not in text,
        "corrected_slot": expected[2] in fields,
        "accepted_channel": expected[3] in fields,
        "release_gate": expected[4] in fields,
        "no_stale_or_internal_details": not re.search(
            r"atlas|wednesday|friday|09:00|11:00|snapshot|verbal|ops-481", text
        ),
        "exact_row": fields == expected and "\n" not in text,
    }
