import type {
  AssessmentFormId,
  PublicAssessmentForm,
  PublicReadingItem,
  SkillTag,
} from "./types";

export type OptionIndex = 0 | 1 | 2;

export interface ServerMcItem {
  id: string;
  number: number;
  part: 1 | 2 | 3;
  skill: Exclude<SkillTag, "grammar">;
  format: "mc";
  context?: string;
  prompt: string;
  options: readonly [string, string, string];
  answerIndex: OptionIndex;
  traps: Partial<Record<OptionIndex, string>>;
}

export interface ServerOpenClozeItem {
  id: string;
  number: number;
  part: 4;
  skill: "grammar";
  format: "open-cloze";
  prompt: string;
  acceptedWords: readonly string[];
  grammarTip: string;
}

export type ServerReadingItem = ServerMcItem | ServerOpenClozeItem;

export interface ServerWritingRubric {
  recipient: string;
  subjectTopic: RegExp;
  connectionKeywords: RegExp;
  requestDetailPattern: RegExp;
  missingIntroTip: string;
  missingConnectionTip: string;
  missingRequestTip: string;
}

export interface ServerAssessmentForm {
  form: AssessmentFormId;
  title: string;
  subtitle: string;
  instructions: string;
  detailPassageTitle: string;
  detailPassage: string;
  vocabularyPassageTitle: string;
  vocabularyPassage: string;
  grammarPassageTitle: string;
  grammarPassage: string;
  readingItems: readonly ServerReadingItem[];
  writing: {
    prompt: string;
    minWords: number;
    maxChars: number;
    contentPoints: readonly [string, string, string];
    rubric: ServerWritingRubric;
  };
}

export const MAX_WRITING_CHARS = 2000;
export const MIN_WRITING_WORDS = 25;

export function countWords(text: string): number {
  const trimmed = text.trim();
  if (!trimmed) return 0;
  return trimmed.split(/\s+/).filter(Boolean).length;
}

export function isAssessmentFormId(value: unknown): value is AssessmentFormId {
  return value === "pre" || value === "post";
}

const SERVER_FORMS: Record<AssessmentFormId, ServerAssessmentForm> = {
  pre: {
    form: "pre",
    title: "Connections Pre-Assessment",
    subtitle: "English A2 · Unit 1 Connections",
    instructions:
      "Exam mode: answer all 12 reading items and the email task, then submit once. No hints or item-by-item checks are shown while testing. Local pilot: responses are not saved.",
    detailPassageTitle: "My First Week in Oak Street",
    detailPassage: [
      "Last month, I moved into a small apartment on Oak Street with my roommate, Kenji. Everything was new, and we did not know anyone in the building. On our third evening, we saw a poster near the elevator about a Saturday neighborhood picnic in the courtyard.",
      "At first, I felt shy because I am not good at starting conversations with strangers. Kenji is much braver than I am. He walked straight up to a woman by the drinks table and said, \"Hi, I'm Kenji from Flat 3A. Are you our neighbor?\" Her name was Sofia, and she actually lived right next door to us in 3B!",
      "Sofia introduced us to her brother, Tariq, and two of her close friends from work. We talked about good bus routes and the best local bakery. Before we left, Sofia gave me her phone number and invited us to her Sunday board-game night. Now Oak Street really feels like home, and I am glad we went downstairs.",
    ].join("\n\n"),
    vocabularyPassageTitle: "Meeting People at a Language Exchange",
    vocabularyPassage:
      "A language exchange is an easy way to practice English. You do not need to feel shy when you (9) ___ a conversation with someone new. Smile, say your name, and ask a simple question. Many people meet a good (10) ___ at these weekly events and stay in touch for years.",
    grammarPassageTitle: "Subject: Our new teammate",
    grammarPassage: [
      "Hi everyone,",
      "Please welcome Ken to our Saturday tennis group. He (11) ___ a close friend of my cousin Hana from university. Ken arrived early today, and he brought (12) ___ own tennis racket.",
      "See you on the court,\nSam",
    ].join("\n\n"),
    readingItems: [
      {
        id: "pre-mm-1",
        number: 1,
        part: 1,
        skill: "main-message",
        format: "mc",
        context:
          "NEW STUDENTS' COFFEE MORNING\nFriday, 9:30 a.m. in Room 12\nCome and meet your new classmates and teachers!\nPlease bring your student card.",
        prompt: "What does this notice tell new students to do?",
        options: [
          "Ask their teachers for a new student card before Friday.",
          "Wait outside Room 12 until their classmates arrive at 9:30.",
          "Bring their student card to Room 12 on Friday morning.",
        ],
        answerIndex: 2,
        traps: {
          0: "Chose an action about getting a new card from teachers instead of following the instruction for existing cards.",
          1: "Chose a detail about waiting outside instead of joining the event inside.",
        },
      },
      {
        id: "pre-mm-2",
        number: 2,
        part: 1,
        skill: "main-message",
        format: "mc",
        context:
          "Hi Tessa, I'm your next-door neighbor in Flat 4B, Samira. My cousin Ben is staying with me this week. Could he use your extra bike on Saturday? Thanks!",
        prompt: "Why did Samira send this message?",
        options: [
          "To ask if her cousin can borrow Tessa's extra bike on Saturday.",
          "To invite Tessa to meet her cousin Ben in Flat 4B this week.",
          "To tell Tessa that she bought a new bike for her cousin.",
        ],
        answerIndex: 0,
        traps: {
          1: "Confuses background context about a visiting cousin with an invitation to visit.",
          2: "Misreads the mention of an extra bike as a recent purchase rather than a request.",
        },
      },
      {
        id: "pre-mm-3",
        number: 3,
        part: 1,
        skill: "main-message",
        format: "mc",
        context:
          "Maya,\nOur new roommate, Chloe, arrives at 6:00 p.m. tonight. I'm at work until 7:00, so could you show her the kitchen and give her the spare key?\n— Dan",
        prompt: "What does Dan want Maya to do at 6:00 p.m.?",
        options: [
          "Meet him at work before Chloe gets to the apartment.",
          "Welcome Chloe and give her the spare key when she arrives.",
          "Leave the spare key in the kitchen for Dan to find at 7:00.",
        ],
        answerIndex: 1,
        traps: {
          0: "Picks a detail about Dan's work schedule rather than the task for Maya.",
          2: "Mixes up who the key is for and turns a mention of the kitchen into a drop-off spot.",
        },
      },
      {
        id: "pre-mm-4",
        number: 4,
        part: 1,
        skill: "main-message",
        format: "mc",
        context:
          "Subject: History project partner\nHi Marco,\nAre you in Professor Patel's Tuesday history group? My usual partner is sick today, so do you want to work with me after class?\nElena",
        prompt: "Why is Elena emailing Marco?",
        options: [
          "To ask if Marco wants to be her project partner today.",
          "To tell Marco that Professor Patel's class is cancelled today.",
          "To ask Marco for Professor Patel's email address.",
        ],
        answerIndex: 0,
        traps: {
          1: "Confuses a partner being sick with the entire class being cancelled.",
          2: "Misreads mentioning Professor Patel's group as asking for contact details.",
        },
      },
      {
        id: "pre-det-1",
        number: 5,
        part: 2,
        skill: "detail",
        format: "mc",
        prompt: "How did the writer and Kenji find out about the picnic?",
        options: [
          "Sofia knocked on their door and told them about it.",
          "They read a poster near the elevator in their building.",
          "They saw people setting up tables in the courtyard on Friday.",
        ],
        answerIndex: 1,
        traps: {
          0: "Confuses meeting Sofia at the picnic with how they first learned about the event.",
          2: "Guesses from the courtyard setting and substitutes Friday for Saturday.",
        },
      },
      {
        id: "pre-det-2",
        number: 6,
        part: 2,
        skill: "detail",
        format: "mc",
        prompt: "Why was the writer nervous at the start of the picnic?",
        options: [
          "The writer found it hard to begin talking to new people.",
          "The writer did not like the drinks on the table.",
          "The writer worried about being left alone by Kenji.",
        ],
        answerIndex: 0,
        traps: {
          1: "Attaches a negative feeling to an incidental object ('drinks table').",
          2: "Misinterprets Kenji walking up to Sofia as abandoning the writer.",
        },
      },
      {
        id: "pre-det-3",
        number: 7,
        part: 2,
        skill: "detail",
        format: "mc",
        prompt: "Who is Tariq?",
        options: [
          "One of Sofia's close friends from work.",
          "The writer's new roommate in Flat 3B.",
          "Sofia's brother, who was at the picnic.",
        ],
        answerIndex: 2,
        traps: {
          0: "Picks another group of people introduced in the same sentence instead of the named person's family role.",
          1: "Mixes up Kenji (roommate in 3A) and Sofia (neighbor in 3B) with Tariq.",
        },
      },
      {
        id: "pre-det-4",
        number: 8,
        part: 2,
        skill: "detail",
        format: "mc",
        prompt: "What did Sofia invite the writer and Kenji to do next?",
        options: [
          "Walk with her to the local bakery on Saturday.",
          "Come to her board-game night on Sunday.",
          "Take the bus together to work on Monday.",
        ],
        answerIndex: 1,
        traps: {
          0: "Turns a conversation topic ('local bakery') into a weekend invitation.",
          2: "Turns another conversation topic ('bus routes') and 'work' into a plan.",
        },
      },
      {
        id: "pre-voc-1",
        number: 9,
        part: 3,
        skill: "vocabulary",
        format: "mc",
        prompt: "Gap (9): You do not need to feel shy when you ___ a conversation with someone new.",
        options: ["speak", "start", "listen"],
        answerIndex: 1,
        traps: {
          0: "Selects a communication verb ('speak') that does not collocate with 'a conversation'.",
          2: "Confuses listening to someone with actively opening a conversation.",
        },
      },
      {
        id: "pre-voc-2",
        number: 10,
        part: 3,
        skill: "vocabulary",
        format: "mc",
        prompt: "Gap (10): Many people meet a good ___ at these weekly events and stay in touch for years.",
        options: ["name", "relative", "friend"],
        answerIndex: 2,
        traps: {
          0: "Picks a noun from the previous sentence ('name') that does not fit 'meet a good ___'.",
          1: "Chooses a family relationship word instead of a social connection formed at an event.",
        },
      },
      {
        id: "pre-gram-1",
        number: 11,
        part: 4,
        skill: "grammar",
        format: "open-cloze",
        prompt: "Gap (11): He ___ a close friend of my cousin Hana from university.",
        acceptedWords: ["is", "'s"],
        grammarTip: "Check subject-verb agreement with the singular third-person subject in the present tense.",
      },
      {
        id: "pre-gram-2",
        number: 12,
        part: 4,
        skill: "grammar",
        format: "open-cloze",
        prompt: "Gap (12): Ken arrived early today, and he brought ___ own tennis racket.",
        acceptedWords: ["his"],
        grammarTip: "Check how the determiner before 'own' agrees with the person mentioned earlier in the sentence.",
      },
    ],
    writing: {
      prompt:
        "You want to join a weekend photography club at your community center. Write a short email (25+ words) to Ms. Lin, the club leader.",
      minWords: MIN_WRITING_WORDS,
      maxChars: MAX_WRITING_CHARS,
      contentPoints: [
        "Introduce yourself (use a made-up name).",
        "Explain how you know a member of the club (for example, your friend or neighbor Tarek).",
        "Ask what time the club meets on Saturday.",
      ],
      rubric: {
        recipient: "lin",
        subjectTopic: /\b(?:photography|photo|club|saturday|join(?:ing)?)\b/,
        connectionKeywords: /\b(?:tarek|club|photography|member|neighbor|neighbour|friend|classmate|coworker|colleague)\b/,
        requestDetailPattern:
          /\b(?:what time|which time|when\s+(?:do|does|is|are|will|we|you|it|the)|at what hour|time\s+(?:does|do|is|the club|you|it)\s+(?:meet|meets|start|starts|begin|begins)|start\s+time|meeting\s+time)\b/,
        missingIntroTip: "Introduce yourself with a made-up name (for example, 'My name is ...').",
        missingConnectionTip: "Write a full sentence explaining how you know a club member such as Tarek.",
        missingRequestTip: "Write a question or polite request asking what time the club meets on Saturday.",
      },
    },
  },
  post: {
    form: "post",
    title: "Connections Post-Assessment",
    subtitle: "English A2 · Unit 1 Connections",
    instructions:
      "Exam mode: answer all 12 reading items and the email task, then submit once. No hints or item-by-item checks are shown while testing. Local pilot: responses are not saved.",
    detailPassageTitle: "A New Desk at the Office",
    detailPassage: [
      "On my first Monday at the city planning office, everyone seemed very busy, and I did not know where to sit. My manager, Ms. Cho, walked me to an empty desk beside a tall window. \"This is your space,\" she said, \"and the man across from you is Victor. He is our senior planner.\"",
      "Victor smiled and stood up to shake my hand. He asked me about my old job and showed me where the tea kettle was in the break room. At lunchtime, Victor introduced me to two colleagues from the events team, Clara and Lucas. We sat together at a wooden bench in the small park behind the building, ate sandwiches, and laughed about our favorite films.",
      "By four o'clock, Clara asked me to join their Wednesday walking group after work. Starting at a new office still makes me a little nervous, but friendly coworkers really make the first day much easier.",
    ].join("\n\n"),
    vocabularyPassageTitle: "Staying Close to Friends",
    vocabularyPassage:
      "Amir lives two streets away from his (9) ___ Nadia, so they often walk to the market together. Even when work keeps them busy, they always (10) ___ a short message on Sunday to plan coffee.",
    grammarPassageTitle: "Subject: Welcome to our study group",
    grammarPassage: [
      "Hi everyone,",
      "Please welcome Farah and Leila to our Friday English practice group. Both Farah and Leila (11) ___ students at City College. Farah and Leila live together, and (12) ___ own apartment is near the library.",
      "Best wishes,\nOwen",
    ].join("\n\n"),
    readingItems: [
      {
        id: "post-mm-1",
        number: 1,
        part: 1,
        skill: "main-message",
        format: "mc",
        context:
          "TUESDAY CONVERSATION TABLE\nEvery Tuesday, 4:00–5:00 p.m. near the window\nOpen to all students who want to practice speaking.\nNo sign-up needed — just sit down and say hello!",
        prompt: "What does this notice say about the conversation table?",
        options: [
          "Students can join on Tuesday without signing up first.",
          "Students must put their names on a list before 4:00 p.m.",
          "Only students who already know each other may sit by the window.",
        ],
        answerIndex: 0,
        traps: {
          1: "Reverses the notice's policy on registration and assumes a sign-up list is required.",
          2: "Adds a restriction on who may attend that contradicts the open invitation in the notice.",
        },
      },
      {
        id: "post-mm-2",
        number: 2,
        part: 1,
        skill: "main-message",
        format: "mc",
        context:
          "Hey Jordan, it's Priya from the front desk. My new colleague, Hannah, is looking for a flat near the station. Is your sister's spare room still free?",
        prompt: "Why did Priya text Jordan?",
        options: [
          "To ask Jordan to meet Hannah at the train station.",
          "To find out if Jordan's sister still has a room to rent.",
          "To tell Jordan that she is leaving her job at the front desk.",
        ],
        answerIndex: 1,
        traps: {
          0: "Confuses 'near the station' (location of the flat) with a meeting place.",
          2: "Misinterprets introducing her workplace ('from the front desk') as quitting.",
        },
      },
      {
        id: "post-mm-3",
        number: 3,
        part: 1,
        skill: "main-message",
        format: "mc",
        context:
          "Alex,\nMy cousin Rosa is coming over for dinner at 7:30. She's vegetarian, so I made pasta with tomatoes. Can you pick up some fresh bread on your way home?\n— Mei",
        prompt: "What does Mei ask Alex to do?",
        options: [
          "Cook pasta with tomatoes before Rosa arrives.",
          "Invite Rosa to stay for dinner at 7:30.",
          "Buy some fresh bread before coming home.",
        ],
        answerIndex: 2,
        traps: {
          0: "Confuses what Mei already cooked ('I made pasta') with what Alex needs to do.",
          1: "Confuses an existing dinner plan with a request to invite Rosa.",
        },
      },
      {
        id: "post-mm-4",
        number: 4,
        part: 1,
        skill: "main-message",
        format: "mc",
        context:
          "Subject: Saturday match ride\nHi Diego,\nMy neighbor, Coach Reed, is driving me to the sports park on Saturday morning. Would you like a ride with us? We leave at 8:15.\nLiam",
        prompt: "Why is Liam writing to Diego?",
        options: [
          "To ask Diego if he can drive Liam to the sports park.",
          "To offer Diego a ride to the Saturday match.",
          "To change the match start time to 8:15 a.m.",
        ],
        answerIndex: 1,
        traps: {
          0: "Reverses the roles of driver and passenger in the message.",
          2: "Confuses the car departure time (8:15) with the match start time.",
        },
      },
      {
        id: "post-det-1",
        number: 5,
        part: 2,
        skill: "detail",
        format: "mc",
        prompt: "Where was the writer's new desk?",
        options: [
          "Next to a tall window, across from Victor.",
          "Inside the break room near the tea kettle.",
          "In Ms. Cho's private office.",
        ],
        answerIndex: 0,
        traps: {
          1: "Confuses the location of the tea kettle with the writer's desk.",
          2: "Assumes the manager gave the writer her own office rather than an empty desk.",
        },
      },
      {
        id: "post-det-2",
        number: 6,
        part: 2,
        skill: "detail",
        format: "mc",
        prompt: "Who are Clara and Lucas?",
        options: [
          "Neighbors who live behind the office building.",
          "Senior planners who share Victor's desk.",
          "Two coworkers from the events team.",
        ],
        answerIndex: 2,
        traps: {
          0: "Confuses eating in the park behind the building with living nearby.",
          1: "Transfers Victor's role ('senior planner') onto Clara and Lucas.",
        },
      },
      {
        id: "post-det-3",
        number: 7,
        part: 2,
        skill: "detail",
        format: "mc",
        prompt: "Where did the group eat lunch?",
        options: [
          "At the writer's new desk by the window.",
          "In a small park behind the office building.",
          "At a cafe near the movie theater.",
        ],
        answerIndex: 1,
        traps: {
          0: "Mixes up the morning desk location with the lunch location.",
          2: "Turns a lunch conversation topic ('favorite films') into a lunch location.",
        },
      },
      {
        id: "post-det-4",
        number: 8,
        part: 2,
        skill: "detail",
        format: "mc",
        prompt: "What did Clara invite the writer to do on Wednesday?",
        options: [
          "Join a walking group after work.",
          "Watch a film together at lunchtime.",
          "Help the events team organize a meeting.",
        ],
        answerIndex: 0,
        traps: {
          1: "Turns 'favorite films' and 'lunchtime' into an invitation.",
          2: "Assumes Clara invited the writer to work on an events-team task.",
        },
      },
      {
        id: "post-voc-1",
        number: 9,
        part: 3,
        skill: "vocabulary",
        format: "mc",
        prompt: "Gap (9): Amir lives two streets away from his ___ Nadia, so they often walk to the market together.",
        options: ["stranger", "roommate", "neighbor"],
        answerIndex: 2,
        traps: {
          0: "Contradicts knowing Nadia well and walking together.",
          1: "Confuses someone living a short walk away with someone sharing the same home.",
        },
      },
      {
        id: "post-voc-2",
        number: 10,
        part: 3,
        skill: "vocabulary",
        format: "mc",
        prompt: "Gap (10): Even when work keeps them busy, they always ___ a short message on Sunday to plan coffee.",
        options: ["talk", "send", "meet"],
        answerIndex: 1,
        traps: {
          0: "Uses an intransitive verb ('talk') that cannot take 'a short message' as an object.",
          2: "Confuses the planned activity ('meet' for coffee) with the action needed for a message.",
        },
      },
      {
        id: "post-gram-1",
        number: 11,
        part: 4,
        skill: "grammar",
        format: "open-cloze",
        prompt: "Gap (11): Both Farah and Leila ___ students at City College.",
        acceptedWords: ["are"],
        grammarTip: "Check subject-verb agreement when two people form a plural subject in the present tense.",
      },
      {
        id: "post-gram-2",
        number: 12,
        part: 4,
        skill: "grammar",
        format: "open-cloze",
        prompt: "Gap (12): Farah and Leila live together, and ___ own apartment is near the library.",
        acceptedWords: ["their"],
        grammarTip: "Check the possessive determiner so it agrees with both people mentioned earlier in the sentence.",
      },
    ],
    writing: {
      prompt:
        "You want to join a Wednesday evening running group at your local park. Write a short email (25+ words) to Mr. Sato, the group organizer.",
      minWords: MIN_WRITING_WORDS,
      maxChars: MAX_WRITING_CHARS,
      contentPoints: [
        "Introduce yourself (use a made-up name).",
        "Explain how you know someone in the group (for example, your coworker or classmate Dani).",
        "Ask where the group meets on Wednesday.",
      ],
      rubric: {
        recipient: "sato",
        subjectTopic: /\b(?:running|run|group|wednesday|park|join(?:ing)?)\b/,
        connectionKeywords: /\b(?:dani|group|running|member|park|neighbor|neighbour|friend|classmate|coworker|colleague)\b/,
        requestDetailPattern:
          /\b(?:where\s+(?:do|does|is|are|will|we|you|they|it|the)|which\s+(?:part|place|area|spot|side|entrance|gate)|what\s+(?:place|part|location|spot|address)|meeting\s+(?:place|point|spot|location)|exact\s+(?:place|location|spot))\b/,
        missingIntroTip: "Introduce yourself with a made-up name (for example, 'My name is ...').",
        missingConnectionTip: "Write a full sentence explaining how you know someone in the group such as Dani.",
        missingRequestTip: "Write a question or polite request asking where the group meets on Wednesday.",
      },
    },
  },
};

function sanitizeReadingItem(item: ServerReadingItem): PublicReadingItem {
  if (item.format === "mc") {
    return {
      id: item.id,
      number: item.number,
      part: item.part,
      skill: item.skill,
      format: "mc",
      ...(item.context !== undefined ? { context: item.context } : {}),
      prompt: item.prompt,
      options: [...item.options] as [string, string, string],
    };
  }
  return {
    id: item.id,
    number: item.number,
    part: item.part,
    skill: item.skill,
    format: "open-cloze",
    prompt: item.prompt,
  };
}

export function getPublicAssessmentForm(formId: AssessmentFormId): PublicAssessmentForm {
  const form = SERVER_FORMS[formId];
  return {
    form: form.form,
    title: form.title,
    subtitle: form.subtitle,
    instructions: form.instructions,
    detailPassageTitle: form.detailPassageTitle,
    detailPassage: form.detailPassage,
    vocabularyPassageTitle: form.vocabularyPassageTitle,
    vocabularyPassage: form.vocabularyPassage,
    grammarPassageTitle: form.grammarPassageTitle,
    grammarPassage: form.grammarPassage,
    readingItems: form.readingItems.map(sanitizeReadingItem),
    writing: {
      prompt: form.writing.prompt,
      minWords: form.writing.minWords,
      maxChars: form.writing.maxChars,
      contentPoints: [...form.writing.contentPoints] as [string, string, string],
    },
  };
}

export function getServerAssessmentForm(formId: AssessmentFormId): ServerAssessmentForm {
  return SERVER_FORMS[formId];
}

export function getAllServerFormsForAudit(): Record<AssessmentFormId, ServerAssessmentForm> {
  return SERVER_FORMS;
}
