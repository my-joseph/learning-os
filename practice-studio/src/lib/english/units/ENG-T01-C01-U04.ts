import type { EnglishServerUnit } from "../types";

export const ENG_T01_C01_U04: EnglishServerUnit = {
  code: "ENG-T01-C01-U04",
  title: "Write a profile",
  stimulus: {
    id: "ENG-U04-PROFILE-01",
    title: "Maya's profile",
    text: "Hi, I'm Maya Chen. I'm from Thailand. I'm an artist. I live in Bangkok. I paint pictures of flowers. Nice to meet you!",
  },
  items: [
    {
      id: "R01",
      version: 1,
      skill: "reading-detail",
      stimulusId: "ENG-U04-PROFILE-01",
      prompt: "What's my name?",
      options: ["Ana Silva", "Maya Chen", "Ken Ito"],
      key: 1,
      traps: [
        "This is a name from another profile. Read the first line again.",
        "This is a name from another profile. Read the first line again.",
      ],
    },
    {
      id: "R02",
      version: 1,
      skill: "reading-detail",
      stimulusId: "ENG-U04-PROFILE-01",
      prompt: "Where do I live?",
      options: ["Bangkok", "Osaka", "Santiago"],
      key: 0,
      traps: [
        "This place is in a different profile. Read the line about where I live.",
        "This place is in a different profile. Read the line about where I live.",
      ],
    },
    {
      id: "R03",
      version: 1,
      skill: "reading-detail",
      stimulusId: "ENG-U04-PROFILE-01",
      prompt: "What's my job?",
      options: ["teacher", "nurse", "artist"],
      key: 2,
      traps: [
        "This job is in a different profile. Read the job line again.",
        "This job is in a different profile. Read the job line again.",
      ],
    },
    {
      id: "R04",
      version: 1,
      skill: "reading-detail",
      stimulusId: "ENG-U04-PROFILE-01",
      prompt: "What do I do?",
      options: ["I paint pictures of flowers.", "I take photos of cats.", "I paint pictures of the sea."],
      key: 0,
      traps: [
        "This line is about a camera. Read the last two profile lines again.",
        "This line gives a different picture topic. Read the last two profile lines again.",
      ],
    },
    {
      id: "E01",
      version: 1,
      skill: "reading-evidence",
      stimulusId: "ENG-U04-PROFILE-01",
      prompt: "Copy the sentence that tells you where I am from.",
      options: [],
      key: "I'm from Thailand.",
      traps: [],
      accepted: ["I'm from Thailand."],
    },
  ],
};
