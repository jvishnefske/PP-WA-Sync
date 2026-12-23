"""get_links.py: parse Wild Apricot audit logs for associations between PayPal recurring
profile ids and Wild Apricot contact ids, and save them in the database."""

import logging
import sys
import time

import database as db
import generalfunctions as gf

log = logging.getLogger("get_links")

PAGE_SIZE = 100
MAX_EMPTY_PAGES = 10
MAX_CONSECUTIVE_ERRORS = 5


def fetch_pages(start_skip, page_size=PAGE_SIZE, fetch=gf.get_profile_links, sleep=time.sleep):
    """Walk the audit log from ``start_skip``; return ``(created, ended, next_skip, finished)``."""
    created, ended = {}, {}
    skip, empty_pages, errors = start_skip, 0, 0
    while True:
        try:
            page = fetch(number=page_size, skip=skip)
        except OSError as err:
            errors += 1
            log.warning("Audit log request failed (%s); attempt %d", err, errors)
            if errors > MAX_CONSECUTIVE_ERRORS:
                return created, ended, skip, False
            sleep(10 * errors)
            continue
        errors = 0
        created.update(page["created"])
        ended.update(page["ended"])
        if not page["created"] and not page["ended"]:
            empty_pages += 1
        if page.get("items", 1) == 0 or empty_pages > MAX_EMPTY_PAGES:
            return created, ended, skip, True
        skip += page_size


def save_links(session, created, ended):
    """Insert new links and mark ended ones; returns ``(new, ended)`` counts."""
    new_count = ended_count = 0
    for profile, contact_id in created.items():
        if session.get(db.Link, profile) is None:
            session.add(db.Link(recurring_id=profile, wa_id=contact_id))
            new_count += 1
    for profile, contact_id in ended.items():
        link = session.get(db.Link, profile)
        if link is None:
            link = db.Link(recurring_id=profile, wa_id=contact_id)
            session.add(link)
        link.ended = True
        ended_count += 1
    session.commit()
    return new_count, ended_count


def run(session, fetch=gf.get_profile_links, sleep=time.sleep):
    last = session.query(db.Status).order_by(db.Status.id.desc()).first()
    if last is not None and not last.complete:
        log.info("Resuming the last audit log scan at %d", last.skip)
        status = last
    else:
        status = db.Status(skip=0)
        session.add(status)
        session.commit()
    created, ended, skip, finished = fetch_pages(status.skip or 0, fetch=fetch, sleep=sleep)
    status.skip = skip
    status.complete = finished
    session.commit()
    new_count, ended_count = save_links(session, created, ended)
    log.info("%d new links, %d ended links (scan %s at %d)", new_count, ended_count,
             "finished" if finished else "paused", skip)
    return new_count, ended_count


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    with db.open_session() as session:
        run(session)
    return 0


if __name__ == "__main__":
    sys.exit(main())
