import { useEffect, useState } from "react";

import { api } from "../api/client";
import type { EmailSummary, StoredReply } from "../api/types";

/** The replies the company sent, by email id: what the client receives. Each one is fetched once. */
export function useReplies(emails: EmailSummary[]): Record<number, StoredReply> {
  const [replies, setReplies] = useState<Record<number, StoredReply>>({});
  useEffect(() => {
    for (const email of emails) {
      if (email.reply_status === "sent" && replies[email.email_id] === undefined) {
        api
          .reply(email.email_id)
          .then((reply) => setReplies((known) => ({ ...known, [email.email_id]: reply })))
          .catch(() => undefined);
      }
    }
  }, [emails, replies]);
  return replies;
}
