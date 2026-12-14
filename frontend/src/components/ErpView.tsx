import { useState } from "react";

import type { Quotation } from "../api/types";
import { money } from "../workflow/steps";

/** The sandbox's demo ERP: draft quotations OrderDesk wrote after an approval (never before). */
export function ErpView({ quotations }: { quotations: Quotation[] }) {
  const [selected, setSelected] = useState<string | null>(null);
  const shown = quotations.find((q) => q.id === selected) ?? quotations[0];

  if (quotations.length === 0) {
    return <div className="empty">No quotation yet. OrderDesk writes one only after a person approves an order.</div>;
  }
  return (
    <div className="erp">
      <div className="note">Demo ERP of this sandbox. The same port has an Odoo adapter, tested in CI.</div>
      <div className="tbl-wrap">
        <table className="erp-list">
          <thead>
            <tr>
              <th>Number</th>
              <th>Customer</th>
              <th>Ref.</th>
              <th>State</th>
              <th className="num">Total</th>
            </tr>
          </thead>
          <tbody>
            {quotations.map((q) => (
              <tr
                key={q.id}
                className={q.id === shown?.id ? "sel" : ""}
                tabIndex={0}
                onClick={() => setSelected(q.id)}
                onKeyDown={(e) => e.key === "Enter" && setSelected(q.id)}
              >
                <td className="mono">{q.id}</td>
                <td>{q.customer ?? "–"}</td>
                <td>{q.client_ref ?? "–"}</td>
                <td>
                  <span className={`state ${q.state === "draft" ? "q" : "x"}`}>{q.state === "draft" ? "Quotation" : "Cancelled"}</span>
                </td>
                <td className="num">{money(q.total)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {shown && (
        <>
          <h3>
            {shown.id} · {shown.customer ?? "–"}
          </h3>
          <div className="tbl-wrap">
            <table>
              <thead>
                <tr>
                  <th>Product</th>
                  <th className="num">Qty</th>
                  <th className="num">Price</th>
                  <th className="num">Subtotal</th>
                </tr>
              </thead>
              <tbody>
                {shown.lines.map((line, index) => (
                  <tr key={index}>
                    <td>
                      {line.name ?? line.code}
                      {line.finish && <> · {line.finish}</>}
                      <br />
                      <span className="code">{line.code}</span>
                    </td>
                    <td className="num">{line.quantity}</td>
                    <td className="num">{money(line.unit_price)}</td>
                    <td className="num">{line.unit_price === null ? "–" : money(line.quantity * line.unit_price)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="total">
            <span>Total excl. VAT</span>
            <span>{money(shown.total)}</span>
          </div>
          <p className="note">OrderDesk only creates draft quotations. Confirming the order stays a decision in the ERP.</p>
        </>
      )}
    </div>
  );
}
