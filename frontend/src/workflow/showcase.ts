// The home page's route showcase: four emails of the demo pack and the real path each takes through the workflow
// graph (layout.ts mirrors workflow/graph.py). Each hop must be an edge of the graph: showcase.test.ts checks it.

export type ShowcaseStep = { node: string; text: string };
export type ShowcaseRoute = { key: string; label: string; email: string; steps: ShowcaseStep[] };

export const ROUTES: ShowcaseRoute[] = [
  {
    key: "order",
    label: "New order",
    email: "“6 mitigeurs noir mat, et 4 colonnes comme la dernière fois.”",
    steps: [
      { node: "classification", text: "Classified as a new order." },
      { node: "new_order", text: "Two lines extracted, quantities exactly as written." },
      { node: "resolve", text: "Code finds the mixers. “Comme la dernière fois” needs the client's history." },
      { node: "resolve_agent", text: "The Resolver agent finds the columns in the last order, SO-1042." },
      { node: "validate", text: "Prices come from the ERP: 2 670,00 € excl. VAT." },
      { node: "review", text: "Above Léa's limit, so Marc approves." },
      { node: "write_draft", text: "A draft quotation is saved in the ERP." },
      { node: "learn", text: "The client's wording is remembered for next time." },
      { node: "draft_reply", text: "A reply is drafted in French." },
      { node: "reply_gate", text: "You send it, or discard it." },
    ],
  },
  {
    key: "quote",
    label: "Price request",
    email: "“Quel est votre prix pour 10 mitigeurs Arvea noir mat ?”",
    steps: [
      { node: "classification", text: "Classified as a price request, not an order." },
      { node: "quote_request", text: "The products asked about are extracted." },
      { node: "resolve", text: "Code finds FA21011 in the catalogue." },
      { node: "validate", text: "Prices come from the ERP, never from the AI." },
      { node: "draft_reply", text: "A priced reply is drafted. Nothing is written to the ERP." },
      { node: "reply_gate", text: "You send the quote, or discard it." },
    ],
  },
  {
    key: "change",
    label: "Change to an order",
    email: "“Finalement, 4 mitigeurs au lieu de 6.”",
    steps: [
      { node: "classification", text: "Classified as a change to an existing order." },
      { node: "link", text: "No order number in the email: code can't decide." },
      { node: "link_agent", text: "The Linker agent finds the draft among the client's orders." },
      { node: "read_changes", text: "The change is read: 4 mixers instead of 6." },
      { node: "resolve", text: "The lines go through the same product search." },
      { node: "validate", text: "The new total is priced from the ERP." },
      { node: "review", text: "A person approves the change." },
      { node: "write_draft", text: "The same draft quotation is updated." },
      { node: "learn", text: "Nothing is learned from a change." },
      { node: "draft_reply", text: "The client is told the order changed." },
      { node: "reply_gate", text: "You send the reply." },
    ],
  },
  {
    key: "after_sales",
    label: "After-sales",
    email: "“The Velona column we installed last week is leaking.”",
    steps: [
      { node: "classification", text: "Classified as after-sales: no order to prepare." },
      { node: "handoff", text: "An internal note for the after-sales team, marked urgent." },
      { node: "draft_reply", text: "An acknowledgement is drafted. It promises no fix and no date." },
      { node: "reply_gate", text: "You send it." },
    ],
  },
];

/** Steps where the workflow waits for a person: the envelope stays longer. */
export const GATES = new Set(["review", "reply_gate"]);
