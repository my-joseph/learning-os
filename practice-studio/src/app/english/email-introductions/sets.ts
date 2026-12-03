export const sets = {
  guided: {
    title: "Guided practice",
    guidance: "Read the subject and first paragraph for the purpose. For your email, group your introduction and connection together, then make a polite request.",
    passage: "Subject: Garden club visit\n\nDear Ms. Ortiz,\n\nI'm Mina Park. I study with your son Noah. Could I visit the garden club this Friday? I can arrive after lunch.\n\nThank you,\nMina Park",
    detail: "When can Mina arrive?",
    writing: "Write a short email to Mr. Sen, who runs a library club. Introduce yourself with a made-up name, explain that you study with his daughter Lila, and ask if you can visit the club.",
  },
  transfer: {
    title: "Independent transfer",
    guidance: "",
    passage: "Subject: Question about equipment\n\nDear Mr. Neri,\n\nMy name is Leo Tran. Your niece Eva is in my class. Could I borrow a camera for our school fair? Eva said I should return it on Monday.\n\nKind regards,\nLeo Tran",
    detail: "When should Leo return the equipment?",
    writing: "Write a short email to Ms. Cole, the school fair coordinator. Introduce yourself with a made-up name, explain that you know her colleague Omar from art class, and ask if you can help at the fair.",
  },
} as const;

export type EmailSet = keyof typeof sets;
