"""The key features on the About page, each explained on a page of its own.

One list, read by both the About page (a card per feature, with its summary)
and the feature pages. Each feature page walks through a class in order --
before, during, after -- saying at every step what the instructor does and
what students see, with a screenshot of that step.

The screenshots live in peer_account/static/peer_account/about/ and are taken
by tests/about_screenshots.py from an invented course, which also writes
manifest.json with each image's display size. Run it again when a page it
photographs changes. A feature's screenshots show only that feature.
"""

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

SCREENSHOT_DIR = Path(__file__).resolve().parent / "static" / "peer_account" / "about"

INSTRUCTOR = "Instructor"
STUDENT = "Student"


@lru_cache(maxsize=1)
def _sizes():
    try:
        return json.loads((SCREENSHOT_DIR / "manifest.json").read_text())
    except (OSError, ValueError):
        return {}


@dataclass(frozen=True)
class Screenshot:
    file: str
    alt: str

    @property
    def width(self):
        return _sizes().get(self.file, [None, None])[0]

    @property
    def height(self):
        return _sizes().get(self.file, [None, None])[1]


@dataclass(frozen=True)
class Step:
    who: str
    title: str
    text: str
    screenshot: Screenshot = None
    more: tuple = ()

    @property
    def screenshots(self):
        return ((self.screenshot,) if self.screenshot else ()) + tuple(self.more)

    @property
    def is_student(self):
        return self.who == STUDENT


@dataclass(frozen=True)
class Phase:
    title: str
    steps: tuple


@dataclass(frozen=True)
class Feature:
    slug: str
    title: str
    icon: str
    summary: str
    intro: str
    phases: tuple
    #: The whole screen, with the part this page explains highlighted.
    overview: Screenshot = None

    @property
    def screenshots(self):
        steps = tuple(
            shot for phase in self.phases for step in phase.steps for shot in step.screenshots
        )
        return ((self.overview,) if self.overview else ()) + steps


FEATURES = (
    Feature(
        slug="layout",
        title="Simple, Consistent Layout",
        icon="bi-layout-sidebar",
        summary=(
            "One simple layout for instructors and students: Course, Lecture and "
            "Polls tabs that work the same on a laptop, tablet or phone, in light "
            "or dark."
        ),
        intro=(
            "Everything in a course is reached from the same three tabs, and every "
            "screen updates by itself as the class goes on, so nobody has to "
            "reload a page or hunt for a button."
        ),
        phases=(
            Phase("At a glance", (
                Step(
                    INSTRUCTOR, "The instructor's screen",
                    "During a lecture: the menu on the left, the course and its Live "
                    "marker at the top, the four lists with a space beside them for "
                    "the student called on, the attendance panel, and below them who has a hand "
                    "up, who has already spoken and the message board.",
                    Screenshot("ui-full-instructor.webp",
                               "The whole instructor lecture screen: menu, lists, "
                               "attendance, hands up, already spoken and message board."),
                ),
                Step(
                    STUDENT, "A student's screen",
                    "The same lecture for a student: the same menu, four large hand "
                    "buttons with their hand up in Green, and the message board "
                    "beside them. A poll appears above the buttons when one starts.",
                    Screenshot("ui-full-student.webp",
                               "The whole student lecture screen: menu, four hand buttons "
                               "and the message board."),
                ),
            )),
            Phase("Finding your way", (
                Step(
                    STUDENT, "Find your courses",
                    "After signing in, the course list shows each course you are in "
                    "as a tile with your role. To join another, enter the enrolment "
                    "code your instructor shares.",
                    Screenshot("ui-course-list.webp",
                               "Two course tiles beside an Enroll in a course box."),
                ),
                Step(
                    INSTRUCTOR, "Move around with the menu",
                    "The menu on the left has three tabs for the course named at its "
                    "top: Course, Lecture and Polls. Press the course name to switch "
                    "to another course. Your name at the bottom opens your profile "
                    "and signing out.",
                    Screenshot("ui-sidebar.webp",
                               "The menu with the course name and the Course, Lecture "
                               "and Polls tabs."),
                ),
            )),
            Phase("The three tabs, part by part", (
                Step(
                    INSTRUCTOR, "Course: the course at a glance",
                    "Who is enrolled, how many students have taken part, the lectures "
                    "to come, and the exports and settings.",
                    Screenshot("ui-course-tab.webp",
                               "A course page with people, participation and lectures, "
                               "exports and settings."),
                ),
                Step(
                    INSTRUCTOR, "Lecture: the live class",
                    "Start and end the lecture, open the lists and call on students, "
                    "with the hands up and the message board below. Live and Poll "
                    "running markers at the top show what is happening.",
                    Screenshot("ui-lecture-tab.webp",
                               "The instructor's lecture screen with the four lists and "
                               "an End Lecture button."),
                ),
                Step(
                    INSTRUCTOR, "Polls: run and review polls",
                    "Write, start and stop polls, and see their results, without "
                    "leaving the lecture.",
                    Screenshot("ui-polls-tab.webp",
                               "The Polls tab with Saved Polls, Create a New Poll and "
                               "a search box."),
                ),
                Step(
                    STUDENT, "The same tabs for students",
                    "Course shows a student's own participation, Lecture has the "
                    "hand buttons, polls and message board, and Polls has past "
                    "results.",
                ),
            )),
            Phase("On any device", (
                Step(
                    STUDENT, "Use it on a phone",
                    "On a phone the page becomes one column with large buttons, and "
                    "the menu button at the top opens the same tabs.",
                    Screenshot("ui-phone.webp",
                               "The lecture screen on a phone, with large list buttons."),
                    (Screenshot("ui-phone-menu.webp",
                                "The menu open on a phone, with the Course, Lecture and "
                                "Polls tabs."),),
                ),
                Step(
                    STUDENT, "Light or dark",
                    "The switch at the bottom of the menu follows the device's "
                    "setting or picks light or dark, and is remembered in that "
                    "browser.",
                    Screenshot("ui-theme-switch.webp",
                               "The switch for following the device, light or dark."),
                    (Screenshot("ui-dark.webp",
                                "A student's lecture screen in the dark theme."),),
                ),
                Step(
                    INSTRUCTOR, "Always up to date",
                    "A hand raised, a list opened, a poll started: every screen shows "
                    "it the moment it happens.",
                ),
            )),
        ),
    ),
    Feature(
        slug="hand-lists",
        title="Multi-Color Hand Lists",
        icon="bi-hand-index-thumb",
        summary=(
            "Four separate hand-raising queues (Green, Blue, Red, Yellow) to "
            "segment questions, quick polls, clarifications, or special activities."
        ),
        intro=(
            "Each lecture has four lists a student can raise their hand in, so "
            "different kinds of contribution wait in different lines. They are "
            "Green, Blue, Red and Yellow; a course can rename them to say what "
            "each is for, or use fewer."
        ),
        overview=Screenshot("overview-hand-lists.webp",
                            "The instructor's lecture screen with Lecture in the menu, the four lists, Hands up and Already spoken highlighted."),
        phases=(
            Phase("Before class", (
                Step(
                    INSTRUCTOR, "Name the lists",
                    "On the lecture screen, the pencil beside a list renames it, "
                    "and students see the new name on their buttons. The funnel "
                    "hides a list the course does not use.",
                ),
            )),
            Phase("During class", (
                Step(
                    INSTRUCTOR, "Start the lecture; every list starts closed",
                    "A lecture always begins with its lists closed and nobody's "
                    "hand up. Nothing can be raised until you open a list.",
                    Screenshot("lists-closed.webp",
                               "Four coloured lists, each with an Enable button and a "
                               "greyed-out Next student button."),
                ),
                Step(
                    STUDENT, "Open the lecture on a phone or laptop",
                    "Students open Lecture from the menu. While the lists are "
                    "closed, their buttons are greyed out.",
                    Screenshot("lists-student-closed.webp",
                               "A student's four list buttons, all greyed out."),
                ),
                Step(
                    INSTRUCTOR, "Open the lists you want",
                    "Press Enable on each list students should use now; Enable "
                    "All opens every list at once. A list's button changes to "
                    "Disable, which closes it again.",
                    Screenshot("lists-open.webp",
                               "Green and Blue open, with Disable buttons; Red and "
                               "Yellow still closed."),
                ),
                Step(
                    STUDENT, "See which lists are open",
                    "Open lists light up with “Tap to raise” the moment "
                    "the instructor opens them, with no reload.",
                    Screenshot("lists-student-open.webp",
                               "Green and Blue buttons ready to tap; Red and Yellow "
                               "greyed out."),
                ),
                Step(
                    STUDENT, "Raise a hand in the right list",
                    "Tap a list to raise a hand in it, and tap again to lower it. "
                    "Tapping another list moves the hand there, unless the course "
                    "lets students hold a place in several lists at once.",
                    Screenshot("lists-student-raised.webp",
                               "The Green button showing Hand up."),
                ),
                Step(
                    INSTRUCTOR, "See who has a hand up and call on someone",
                    "Hands up lists everyone waiting, the list they are in and "
                    "whether they have spoken yet this class. Choose next beside a "
                    "name calls on that student; Next student on a list calls on one "
                    "of the students waiting in it, favouring those who have not "
                    "spoken yet. The name appears beside the lists, and Undo Last "
                    "Call reverses a call made by mistake.",
                    Screenshot("lists-called.webp",
                               "The lists with “Green: Avery Chen” shown beside them."),
                    (Screenshot("lists-hands-up.webp",
                                "A table of students with their hands up, the list each is "
                                "in, whether they have spoken, and a Choose next button "
                                "under each name."),),
                ),
                Step(
                    STUDENT, "Find out you have been called on",
                    "The student called on is told so on their screen, and their "
                    "hand comes down.",
                    Screenshot("lists-student-picked.webp",
                               "A message reading “You have been picked to speak. "
                               "The instructor has called on you.”"),
                ),
                Step(
                    INSTRUCTOR, "Keep track as the class goes on",
                    "Already spoken shows who has spoken, in which list and how "
                    "often. Clear empties one list; Disable closes it.",
                    Screenshot("lists-spoken.webp",
                               "The Already spoken table with one student in it."),
                ),
            )),
            Phase("After class", (
                Step(
                    INSTRUCTOR, "End the lecture",
                    "End Lecture lowers every hand that is still up. Every raise "
                    "and every call has been recorded for participation scoring.",
                ),
            )),
        ),
    ),
    Feature(
        slug="polls",
        title="Live Polls",
        icon="bi-bar-chart",
        summary=(
            "Multiple-choice, Likert, numerical, participation and written-answer "
            "polls, run in the lecture, with results as students respond."
        ),
        intro=(
            "A poll asks the whole room at once. Write it before class or on the "
            "spot, start it from the Polls tab, and it appears on every student's "
            "lecture screen. There are five kinds, each suited to a different "
            "question."
        ),
        overview=Screenshot("overview-polls.webp",
                            "The Polls tab, with the Polls item in the menu and a running poll's results highlighted."),
        phases=(
            Phase("Writing a poll", (
                Step(
                    INSTRUCTOR, "Create a new poll",
                    "On the Polls tab, Create a New Poll. Give it a title, write the "
                    "question (with formatting and formulas) or take a screenshot of "
                    "a window to show instead, and choose the kind of poll under Poll "
                    "Mode. Save it for later or start it straight away.",
                    Screenshot("polls-create.webp",
                               "The poll editor with title, question mode, the five poll "
                               "modes, correct answers, and the choice between saving "
                               "answers and anonymous answers."),
                ),
                Step(
                    INSTRUCTOR, "Decide what is kept",
                    "Save Participation and Answer records who answered and what. "
                    "Anonymous answers records who took part but never which answer "
                    "anyone gave, and shows results only once three students have "
                    "answered.",
                ),
            )),
            Phase("The kinds of poll", (
                Step(
                    INSTRUCTOR, "Multiple choice",
                    "Answers you name yourself: A to E to begin with, renamed with "
                    "the pencil, with more added or removed. Mark the correct answers "
                    "if there are any, and turn on Single choice only to allow just "
                    "one. Students tap their answers and press Submit.",
                    Screenshot("polls-kind-multiple.webp",
                               "A multiple-choice question with three named answers."),
                ),
                Step(
                    INSTRUCTOR, "Likert",
                    "A five-point scale from Strongly disagree to Strongly agree, "
                    "filled in for you: for opinions, and for how sure students feel.",
                    Screenshot("polls-kind-likert.webp",
                               "A statement with five answers from Strongly disagree to "
                               "Strongly agree."),
                ),
                Step(
                    INSTRUCTOR, "Numerical",
                    "A scale of 1 to 5, filled in for you, for quick ratings.",
                    Screenshot("polls-kind-numerical.webp",
                               "A question answered on a scale of 1 to 5."),
                ),
                Step(
                    STUDENT, "Participation: pick the list to speak in",
                    "The answers are the course's lists. Each student chooses the "
                    "one that fits what they want to say.",
                    Screenshot("polls-kind-participation.webp",
                               "A poll whose answers are the lists Green, Blue, Red and "
                               "Yellow."),
                ),
                Step(
                    INSTRUCTOR, "Participation: move the hands",
                    "After Stop Poll, Move Student Hands to Lists raises every "
                    "student's hand in the list they chose and opens those lists, "
                    "ready to call on.",
                    Screenshot("polls-kind-participation-results.webp",
                               "Results by list, with a Move Student Hands to Lists "
                               "button."),
                ),
                Step(
                    STUDENT, "Text response: answer in words",
                    "Students write a short answer, within the number of words the "
                    "instructor allows, and see the count as they type.",
                    Screenshot("polls-kind-text.webp",
                               "A question with a box for a 3 to 30 word answer and a "
                               "word count."),
                ),
                Step(
                    INSTRUCTOR, "Text response: read the answers",
                    "Answers are listed as they arrive, without names until you press "
                    "Show names, so they can be read out or shown on the screen.",
                    Screenshot("polls-kind-text-results.webp",
                               "Five written answers listed without names, with a Show "
                               "names button."),
                ),
            )),
            Phase("During class", (
                Step(
                    STUDENT, "Answer on the lecture screen",
                    "A started poll appears on every student's lecture screen. Choose "
                    "an answer and press Submit.",
                    Screenshot("polls-student-answer.webp",
                               "A poll with four answers, Sometimes selected, and a Submit "
                               "button."),
                ),
                Step(
                    INSTRUCTOR, "Watch the answers come in",
                    "Results update as students submit. Stop Poll closes it.",
                    Screenshot("polls-results.webp",
                               "A bar chart of nine answers, with a Stop Poll button."),
                ),
            )),
            Phase("After the poll", (
                Step(
                    STUDENT, "Look back at the results",
                    "On the Polls tab, View Past Poll Results lists the polls the "
                    "instructor has chosen to share; open one to see its results.",
                    Screenshot("polls-student-results.webp",
                               "A student's list of past polls."),
                ),
                Step(
                    INSTRUCTOR, "Reuse and keep polls",
                    "Saved Polls keeps every poll: start it again, duplicate or edit "
                    "it, choose whether students may see its results, or move polls "
                    "between courses as a file. A stopped poll's results and chart "
                    "can be downloaded.",
                    Screenshot("polls-saved.webp",
                               "A list of saved polls with search and sorting."),
                ),
            )),
        ),
    ),
    Feature(
        slug="message-board",
        title="Message Board",
        icon="bi-chat-square-text",
        summary=(
            "Students ask questions during the lecture without interrupting; you "
            "answer, share answers with the whole class, or keep the board tidy."
        ),
        intro=(
            "Every lecture has a message board beside the lists, for the question "
            "a student would not interrupt the class to ask."
        ),
        overview=Screenshot("overview-message-board.webp",
                            "The instructor's lecture screen with Lecture in the menu and the Message Board highlighted."),
        phases=(
            Phase("During class", (
                Step(
                    STUDENT, "Ask without interrupting",
                    "Type a question in the Message Board on the lecture screen and "
                    "send it.",
                    Screenshot("messages-student-write.webp",
                               "A student typing a question into the message board."),
                ),
                Step(
                    INSTRUCTOR, "Answer when it suits the lecture",
                    "Messages arrive on your Message Board as they are sent. Reply to "
                    "one, or broadcast it with the megaphone to show it to the whole "
                    "class.",
                    Screenshot("messages-instructor.webp",
                               "The instructor's message board with three student "
                               "messages, two answered."),
                ),
                Step(
                    STUDENT, "Read the answer",
                    "The reply appears under the student's message.",
                    Screenshot("messages-student-reply.webp",
                               "A student's message with the instructor's reply beneath it."),
                ),
                Step(
                    INSTRUCTOR, "Keep the board in order",
                    "Hide a message, block a student from posting (Blocked List "
                    "shows who is blocked), or press Disable to turn the board off "
                    "for the lecture.",
                ),
            )),
            Phase("After class", (
                Step(
                    INSTRUCTOR, "Keep a record",
                    "Every message-board post can be downloaded as a spreadsheet from "
                    "the course page.",
                ),
            )),
        ),
    ),
    Feature(
        slug="session-management",
        title="Automated Session Management",
        icon="bi-calendar-check",
        summary=(
            "Schedule sessions in advance, auto-start and auto-end based on "
            "course settings or manual overrides."
        ),
        intro=(
            "Set up a course's lecture times once, at the start of term, and "
            "Agora opens and closes each lecture on time. You can still start "
            "or end one by hand whenever the class does not follow the plan."
        ),
        overview=Screenshot("overview-session-management.webp",
                            "The course settings with Course in the menu and the Lectures section and its calendar highlighted."),
        phases=(
            Phase("Before the term", (
                Step(
                    INSTRUCTOR, "Set when lectures repeat",
                    "In the course settings under Lectures, Change when lectures "
                    "repeat takes the days of the week, the start and end times, "
                    "and the first and last date of the term.",
                    Screenshot("schedule-pattern.webp",
                               "A weekly pattern: Monday and Tuesday, 13:00 to 14:20, "
                               "from 1 December to 1 February."),
                ),
                Step(
                    INSTRUCTOR, "Check the term on the calendar",
                    "The calendar shows every lecture the pattern gives the term. "
                    "Mark a holiday as no lecture, so it counts for nobody, or a "
                    "lecture as held but not graded.",
                    Screenshot("schedule-calendar.webp",
                               "Two months of calendar with Monday and Tuesday lectures "
                               "marked."),
                ),
                Step(
                    INSTRUCTOR, "Choose whether lectures start by themselves",
                    "With Start lectures automatically on, each lecture opens at "
                    "its scheduled time without anyone pressing anything. Turn it "
                    "off to start every lecture by hand. Times follow the course's "
                    "own time zone.",
                    Screenshot("schedule-auto-start.webp",
                               "The Start lectures automatically setting, ticked."),
                ),
            )),
            Phase("At class time", (
                Step(
                    INSTRUCTOR, "The lecture opens, or you open it",
                    "At its time the lecture goes Live on its own. To begin early, "
                    "or with automatic starts off, press Start Lecture.",
                    Screenshot("schedule-start-button.webp",
                               "The lecture screen's title with a Start Lecture button."),
                ),
                Step(
                    STUDENT, "Join the lecture",
                    "Students press Join the lecture on the course page, or open "
                    "Lecture from the menu. The screen comes alive as soon as the "
                    "lecture starts.",
                    Screenshot("schedule-student-home.webp",
                               "A course page with a Join the lecture button."),
                ),
                Step(
                    INSTRUCTOR, "It ends on time",
                    "The lecture closes at its scheduled end, lowering any hands "
                    "still up. Press End Lecture to finish early; a lecture started "
                    "early still runs to its scheduled end.",
                ),
            )),
            Phase("After class", (
                Step(
                    INSTRUCTOR, "Look back at any lecture",
                    "Lectures lists every lecture held, with its attendance. Open "
                    "one to see who raised a hand and who was called on.",
                    Screenshot("schedule-lectures.webp",
                               "A table of past lectures by date."),
                ),
            )),
        ),
    ),
    Feature(
        slug="participation-scoring",
        title="Live Participation Scoring",
        icon="bi-graph-up-arrow",
        summary=(
            "Points are awarded automatically as students speak, with bonus "
            "points for follow-on contributions."
        ),
        intro=(
            "Every hand raised in a lecture is recorded as it happens and "
            "turned into a participation grade by the rubric the course chooses, "
            "so the grade is ready at the end of term and every student can see "
            "how theirs is worked out."
        ),
        overview=Screenshot("overview-participation-scoring.webp",
                            "The course page with Course in the menu, the participation summary, Participation grading and Participation data highlighted."),
        phases=(
            Phase("Before the term", (
                Step(
                    INSTRUCTOR, "Choose how participation is graded",
                    "Under Participation grading in the course settings, start from "
                    "a scheme – attendance, contributions across the term, "
                    "attendance and contributions, or each lecture graded on its own "
                    "– then adjust which lists count, what a hand raise is "
                    "worth, any extra for being chosen to speak, and how many weak "
                    "lectures are dropped.",
                    Screenshot("scoring-preset.webp",
                               "The Start from setting, offering the ready-made schemes."),
                ),
                Step(
                    INSTRUCTOR, "Read the grade back in plain words",
                    "Above the settings, Agora describes the grade the settings "
                    "produce. Check that it says what you mean.",
                    Screenshot("scoring-summary.webp",
                               "A summary explaining that each lecture is graded on its "
                               "own and how the marks are curved."),
                ),
            )),
            Phase("During class", (
                Step(
                    STUDENT, "Take part",
                    "Raising a hand counts as a contribution each time the "
                    "instructor calls on someone while it is up, whether or not "
                    "the student is the one chosen. There is nothing else for "
                    "students to do.",
                ),
                Step(
                    INSTRUCTOR, "Teach as usual",
                    "Opening lists and calling on students is all it takes. Agora "
                    "keeps the count; there is nothing to mark by hand.",
                ),
            )),
            Phase("After class", (
                Step(
                    STUDENT, "See your own standing",
                    "The course page shows how many hand raises have counted so far "
                    "and how the last lecture went.",
                    Screenshot("scoring-student-summary.webp",
                               "Your participation: 22 hand raises counted across 7 of "
                               "the 11 graded lectures."),
                ),
                Step(
                    STUDENT, "See how the grade is worked out",
                    "View details shows each lecture's count against the class "
                    "median. Students see their own record only: no other names "
                    "and no ranking.",
                    Screenshot("scoring-student-chart.webp",
                               "A bar chart of one student's hand raises in each lecture, "
                               "with the class median marked."),
                ),
                Step(
                    INSTRUCTOR, "Follow the class",
                    "The course page shows how many students have taken part, and "
                    "the median and highest number of contributions.",
                    Screenshot("scoring-course.webp",
                               "29 of 30 students have taken part across 11 lectures."),
                ),
                Step(
                    INSTRUCTOR, "Export the grades",
                    "Download or email the participation grades, one row per "
                    "student, ready for the gradebook. The other reports show how "
                    "each grade was reached. A course can offer the export as "
                    "each lecture ends.",
                    Screenshot("scoring-export.webp",
                               "The export dialog with participation grades, hands raised "
                               "by lecture and everything recorded."),
                ),
            )),
        ),
    ),
    Feature(
        slug="classroom-microphone",
        title="Classroom Microphone",
        icon="bi-mic",
        summary=(
            "Chosen students can speak through their device's microphone and "
            "the classroom speakers. Instructors can keep an iPad silent while a "
            "laptop runs sound-only mode."
        ),
        intro=(
            "In a large room a student's voice does not carry. With the "
            "classroom microphone on, the student you call on speaks into their "
            "own phone and is heard through the room's speakers. Agora does not "
            "record the audio."
        ),
        overview=Screenshot("overview-classroom-microphone.webp",
                            "The instructor's lecture screen with Lecture in the menu and the classroom sound bar highlighted."),
        phases=(
            Phase("Before class", (
                Step(
                    INSTRUCTOR, "Turn it on for the course",
                    "Under Running a lecture in the course settings, tick Classroom "
                    "microphone. It is off by default, and while it is off nobody "
                    "in the course sees any of it.",
                    Screenshot("microphone-setting.webp",
                               "The Classroom microphone setting in the course settings."),
                ),
                Step(
                    INSTRUCTOR, "Set up the laptop on the room speakers",
                    "Sign in on the laptop connected to the speakers, open Sound "
                    "settings and Open sound-only mode, then press Start classroom "
                    "sound and test the speakers at a low volume. Run the lecture "
                    "from another device, such as an iPad, with Play sound on this "
                    "device left off.",
                    Screenshot("microphone-sound-page.webp",
                               "The sound-only page with Start classroom sound, Play sound "
                               "on this device, a volume slider and Test speakers."),
                ),
            )),
            Phase("During class", (
                Step(
                    INSTRUCTOR, "Call on a student as usual",
                    "Choosing a student from any list gives them the microphone. "
                    "The instructor's screen says whose turn it is.",
                    Screenshot("microphone-instructor.webp",
                               "The instructor's sound bar, waiting for Avery Chen."),
                ),
                Step(
                    STUDENT, "Speak through the phone",
                    "The student called on presses Start microphone and allows the "
                    "browser to use it, then speaks with the phone close to their "
                    "mouth. Nothing starts until they choose to.",
                    Screenshot("microphone-student.webp",
                               "The student's Classroom microphone panel with a Start "
                               "microphone button and advice on using it."),
                ),
                Step(
                    INSTRUCTOR, "Stay in control",
                    "Mute the student at any moment from either device. Calling on "
                    "someone else stops the previous microphone.",
                ),
                Step(
                    STUDENT, "Finish speaking",
                    "Press Stop microphone when done. The last speaker can restart "
                    "for a follow-up until the next student starts theirs.",
                ),
            )),
            Phase("After class", (
                Step(
                    INSTRUCTOR, "End the lecture",
                    "Ending the lecture removes every microphone permission. Audio "
                    "never restarts by itself.",
                ),
            )),
        ),
    ),
)

BY_SLUG = {feature.slug: feature for feature in FEATURES}

#: The features "Why Agora?" presents and links to itself, so the About page
#: leaves them out of its cards of other key features. Their pages stay in
#: the Previous and Next run through every feature.
IN_WHY_AGORA = ("hand-lists", "polls")

#: Features left out of the About page's cards for now. The page itself is
#: still there, reached through Previous and Next. Empty this to bring the
#: cards back.
HIDDEN_FOR_NOW = ("classroom-microphone",)
