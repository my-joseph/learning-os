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
        "Check the spelling of each name in the profile.",
        "Read the profile again and find the full name.",
      ],
    },
    {
      id: "R02",
      version: 1,
      skill: "reading-detail",
      stimulusId: "ENG-U04-PROFILE-01",
      prompt: "Which city is in the profile?",
      options: ["New Delhi", "Buenos Aires", "Chiang Mai"],
      key: 2,
      traps: [
        "Read the profile again. Which sentence is about a city?",
        "Check the city name in the profile word by word.",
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
        "Read the profile again. Which sentence is about a job?",
        "Check the job word in the profile carefully.",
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
        "Read each sentence in the profile. Which one matches?",
        "Compare this sentence with each sentence in the profile.",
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
