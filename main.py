# -*- coding: utf-8 -*-
"""Grades.com Reviews for Ulauncher (extension API v2).

Type the keyword (default "gr") to see each of your businesses on Grades.com
with its star rating, review count and how many reviews need a reply. Type
more to filter by business name or city. Enter opens the business's reviews
in the Grades.com dashboard; Alt+Enter opens the reviews that need a reply.

Read-only. The logic lives in grades_reviews.py; this file only connects it to
Ulauncher.
"""
import logging

from ulauncher.api.client.EventListener import EventListener
from ulauncher.api.client.Extension import Extension
from ulauncher.api.shared.action.HideWindowAction import HideWindowAction
from ulauncher.api.shared.action.OpenUrlAction import OpenUrlAction
from ulauncher.api.shared.action.RenderResultListAction import RenderResultListAction
from ulauncher.api.shared.event import KeywordQueryEvent
from ulauncher.api.shared.item.ExtensionResultItem import ExtensionResultItem

import grades_reviews

ICON = "images/icon.png"
logger = logging.getLogger(__name__)


def to_action(url):
    link = grades_reviews.safe_url(url)
    return OpenUrlAction(link) if link else HideWindowAction()


def to_items(rows):
    return [ExtensionResultItem(icon=ICON,
                                name=r["name"],
                                description=r["description"],
                                highlightable=False,
                                on_enter=to_action(r["url"]),
                                on_alt_enter=to_action(r["alt_url"]))
            for r in rows]


class KeywordQueryEventListener(EventListener):
    def on_event(self, event, extension):
        rows = grades_reviews.query(event.get_argument() or "", extension.preferences)
        return RenderResultListAction(to_items(rows))


class GradesReviewsExtension(Extension):
    def __init__(self):
        super(GradesReviewsExtension, self).__init__()
        self.subscribe(KeywordQueryEvent, KeywordQueryEventListener())


if __name__ == "__main__":
    GradesReviewsExtension().run()
