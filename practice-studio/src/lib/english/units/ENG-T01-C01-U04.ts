import "server-only";
import type { EnglishServerUnit } from "../types";

export const ENG_T01_C01_U04: EnglishServerUnit = {
  code: "ENG-T01-C01-U04",
  title: "Write a profile",
  stimulus: {
    id: "ENG-U04-PROFILE-01",
    title: "A profile",
    text: "Hi! I'm Maya Chen. I'm from Thailand. I'm an artist. I live in Chiang Mai. I paint pictures of flowers. Nice to meet you!",
  },
  items: [
    {
      id: "R01",
      version: 1,
      skill: "reading-detail",
      stimulusId: "ENG-U04-PROFILE-01",
      prompt: "What is the name in this profile?",
      options: ["Lina Park", "Maya Chen", "Ken Ito"],
      key: 1,
      traps: [
        "Lina Park is not in the profile. Look for a full name with capital letters.",
        "Ken Ito is not in the profile. Check each name in the profile again.",
      ],
    },
    {
      id: "R02",
      version: 1,
      skill: "reading-detail",
      stimulusId: "ENG-U04-PROFILE-01",
      prompt: "Which city is in the profile?",
      options: ["Lima", "Seoul", "Chiang Mai"],
      key: 2,
      traps: [
        "Lima is a city, but it is not in this profile. Look for 'I live in'.",
        "Seoul is not in this profile. Read the sentence about where this person lives.",
      ],
    },
    {
      id: "R03",
      version: 1,
      skill: "reading-detail",
      stimulusId: "ENG-U04-PROFILE-01",
      prompt: "What is the job in the profile?",
      options: ["artist", "doctor", "chef"],
      key: 0,
      traps: [
        "Doctor is a job, but it is not in this profile. Find the sentence about a job.",
        "Chef is not in this profile. Look for 'I'm a' or 'I'm an'.",
      ],
    },
    {
      id: "R04",
      version: 1,
      skill: "reading-detail",
      stimulusId: "ENG-U04-PROFILE-01",
      prompt: "Which sentence is in the profile?",
      options: ["I take photos of the city.", "I paint pictures of flowers.", "I cook food for my friends."],
      key: 1,
      traps: [
        "This profile does not talk about photos or a city.",
        "This profile does not talk about food or cooking.",
      ],
    },
    {
      id: "E01",
      version: 1,
      skill: "reading-evidence",
      stimulusId: "ENG-U04-PROFILE-01",
      prompt: "Copy the sentence that tells you where this person is from.",
      options: [],
      key: "I'm from Thailand.",
      traps: ["Copy the words exactly as they are in the profile."],
      accepted: ["I'm from Thailand."],
    },
  ],
};
