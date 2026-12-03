import "server-only";
import type { EnglishServerUnit } from "../types";

export const ENG_T01_C01_U04: EnglishServerUnit = {
  code: "ENG-T01-C01-U04",
  title: "Write a profile",
  stimulus: {
    id: "ENG-U04-PROFILE-01",
    title: "Maya's profile",
    text: "Hi, I'm Maya Chen. I'm from Thailand. I'm an artist. I live in Bangkok. I paint pictures of flowers. Bye for now!",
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
        "Lina Park is not the name after 'I'm'.",
        "Ken Ito is not the name after 'I'm'.",
      ],
    },
    {
      id: "R02",
      version: 1,
      skill: "reading-detail",
      stimulusId: "ENG-U04-PROFILE-01",
      prompt: "Maya lives in …",
      options: ["Lima", "Seoul", "Bangkok"],
      key: 2,
      traps: [
        "Lima is not the city after 'I live in'.",
        "Seoul is not the city after 'I live in'.",
      ],
    },
    {
      id: "R03",
      version: 1,
      skill: "reading-detail",
      stimulusId: "ENG-U04-PROFILE-01",
      prompt: "What is Maya's job?",
      options: ["artist", "doctor", "chef"],
      key: 0,
      traps: [
        "Doctor is a job word, but it does not match this profile's job sentence.",
        "Chef is a job word, but it does not match this profile's job sentence.",
      ],
    },
    {
      id: "R04",
      version: 1,
      skill: "reading-detail",
      stimulusId: "ENG-U04-PROFILE-01",
      prompt: "Which sentence is in Maya's profile?",
      options: ["My music is for class.", "I paint pictures of flowers.", "Books are fun after class."],
      key: 1,
      traps: [
        "This sentence says 'My music', but that is not in this profile.",
        "This sentence says 'Books are fun', but that is not in this profile.",
      ],
    },
    {
      id: "E01",
      version: 1,
      skill: "reading-evidence",
      stimulusId: "ENG-U04-PROFILE-01",
      prompt: "Copy the sentence that tells you where Maya is from.",
      options: [],
      key: "I'm from Thailand.",
      traps: [],
      accepted: ["I'm from Thailand."],
    },
  ],
};
