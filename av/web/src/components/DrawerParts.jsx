// Presentational sections of the task drawer: Description, Ticket, History, and the folded line of
// empty parts.
import { stamp } from "../state/time.js";
import { ActivityFeed } from "./ActivityFeed.jsx";
import { ReplyBox } from "./ReplyBox.jsx";

export function DrawerDescription({ root, data, failed, onRetry }) {
  return (
    <section id={`${root}-description`} className="drawer-part drawer-md">
      <h3 className="drawer-name">Description</h3>
      {data ? (
        <>
          {data.description_html && <div className="drawer-render" dangerouslySetInnerHTML={{ __html: data.description_html }} />}
          {data.notes_html && <div className="drawer-render drawer-notes" dangerouslySetInnerHTML={{ __html: data.notes_html }} />}
        </>
      ) : failed ? (
        <p className="drawer-note" role="alert">
          The task’s details could not be loaded.{" "}
          <button type="button" className="drawer-btn" onClick={onRetry}>
            Retry
          </button>
        </p>
      ) : (
        <p className="drawer-note" role="status">
          Loading the description…
        </p>
      )}
    </section>
  );
}

export function DrawerTicket({ root, data, failed, doc, onOpenDoc, onRetry }) {
  return (
    <section id={`${root}-ticket`} className="drawer-part drawer-md">
      <div className="drawer-ticket-top">
        <h3 className="drawer-name">
          Ticket
          {data?.ticket?.path && (
            <code className="drawer-ticket-path" title={data.ticket.path}>
              {" · "}
              {data.ticket.path.split("/").pop()}
            </code>
          )}
        </h3>
        <button type="button" className="drawer-btn" onClick={onOpenDoc}>
          Open as doc
        </button>
      </div>
      {doc && (
        <p className="drawer-note" role="alert">
          {doc}
        </p>
      )}
      {data?.ticket ? (
        <div className="drawer-render" dangerouslySetInnerHTML={{ __html: data.ticket.html }} />
      ) : (
        <p className="drawer-note" role={failed ? "alert" : "status"}>
          {failed ? "The ticket could not be loaded. " : "Loading the ticket…"}
          {failed && (
            <button type="button" className="drawer-btn" onClick={onRetry}>
              Retry
            </button>
          )}
        </p>
      )}
    </section>
  );
}

export function DrawerHistory({ root, data, failed, onRetry }) {
  return (
    <section id={`${root}-history`} className="drawer-part">
      <h3 className="drawer-name">History</h3>
      {data?.history?.length ? (
        <ol className="drawer-history">
          {data.history.map((entry, at) => (
            <li key={at}>
              {entry.at && <time className="drawer-note">{stamp(entry.at)}</time>} {entry.field}:{" "}
              {entry.from ?? "—"} → {entry.to ?? "—"}
            </li>
          ))}
        </ol>
      ) : (
        <p className="drawer-note" role={failed ? "alert" : "status"}>
          {failed ? "The history could not be loaded. " : "Loading the history…"}
          {failed && (
            <button type="button" className="drawer-btn" onClick={onRetry}>
              Retry
            </button>
          )}
        </p>
      )}
    </section>
  );
}

export function DrawerEmpties({ root, quiet, part }) {
  const items = [
    quiet.description && <section key="description" id={`${root}-description`}>No description</section>,
    quiet.activity && <section key="activity" id={`${root}-activity`}><ActivityFeed {...part} quiet /></section>,
    quiet.reply && <section key="reply" id={`${root}-reply`}><ReplyBox {...part} /></section>,
    quiet.history && <section key="history" id={`${root}-history`}>No history yet</section>,
  ].filter(Boolean);
  if (!items.length) return null;
  // Each empty part keeps its id, where the address and the keys find it, on one shared line.
  return (
    <div className="drawer-empties drawer-note">
      {items.flatMap((one, at) => (at ? [<span key={`gap-${at}`} aria-hidden="true">{" · "}</span>, one] : [one]))}
    </div>
  );
}
