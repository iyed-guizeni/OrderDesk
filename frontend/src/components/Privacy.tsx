/** The short privacy notice (§2.4): no account, no personal data, one strictly necessary cookie. */
export function Privacy({ captcha }: { captcha: boolean }) {
  return (
    <details className="privacy">
      <summary>Privacy</summary>
      <ul>
        <li>
          No account and no personal data. Your sandbox is a private copy of a fictional company, deleted after 24
          hours, or at once with <b>Delete sandbox</b>.
        </li>
        <li>
          One strictly necessary cookie keeps your sandbox. It holds a random token; the server stores only its hash.
          No tracking, no analytics.
        </li>
        <li>
          Emails you send are processed by hosted AI models on free tiers, which may keep requests to improve their
          service. <b>Use synthetic data only:</b> never type real names, addresses or customer details.
        </li>
        <li>
          To limit abuse, the server counts new sandboxes per network with a keyed hash of your IP address that changes
          every day. Raw IP addresses are not stored.
        </li>
        {captcha && (
          <li>
            Cloudflare Turnstile checks that you are a person before a sandbox is created. Cloudflare processes
            technical data from your browser for this check.
          </li>
        )}
      </ul>
    </details>
  );
}
