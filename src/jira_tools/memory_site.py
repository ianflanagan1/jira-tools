"""A Jira site held in memory, for the commands' tests to stand in for api.send and api.upload:
it keeps issues, their comments, attachments, worklogs, watchers and statuses, and people, and
answers each request as Jira would. Only test code builds one."""

import re
import urllib.parse
from collections.abc import Mapping
from typing import final

from cli_kit.outcome import Failure

from jira_tools import api
from jira_tools.config import Config
from jira_tools.json_values import as_text, at, decode, listed, mapping, mappings, text

SITE = "https://me.atlassian.net"

# Each status, in workflow order, and its category.
STATUSES = {
    "To Do": "new",
    "In Progress": "indeterminate",
    "In Review": "indeterminate",
    "Done": "done",
    "Ready": "new",
}

# Jira's default link types.
LINK_TYPES: list[dict[str, object]] = [
    {"id": "1", "name": "Blocks", "inward": "is blocked by", "outward": "blocks"},
    {"id": "2", "name": "Cloners", "inward": "is cloned by", "outward": "clones"},
    {"id": "3", "name": "Duplicate", "inward": "is duplicated by", "outward": "duplicates"},
    {"id": "4", "name": "Relates", "inward": "relates to", "outward": "relates to"},
]

# The space's issue types, and what else its issues can have.
ISSUE_TYPES: list[dict[str, object]] = [
    {"id": "10001", "name": "Task", "subtask": False},
    {"id": "10002", "name": "Bug", "subtask": False},
    {"id": "10003", "name": "Subtask", "subtask": True},
]
PRIORITIES = ["Highest", "High", "Medium", "Low", "Lowest"]
COMPONENTS = ["Scanner", "API"]
VERSIONS: list[dict[str, object]] = [
    {"name": "1.0", "archived": True},
    {"name": "1.1", "archived": False},
    {"name": "1.2", "archived": False},
]
# Fields whose changes Jira takes as a list of {"add": {"name": ...}} or {"remove": ...}.
NAMED_LISTS = ("components", "fixVersions", "versions")

# The Resolution field on a move's screen, as Jira gives it with the move.
RESOLUTION: dict[str, object] = {
    "required": True,
    "schema": {"type": "resolution", "system": "resolution"},
    "name": "Resolution",
    "key": "resolution",
    "hasDefaultValue": False,
    "operations": ["set"],
    "allowedValues": [
        {"id": "10000", "name": "Done"},
        {"id": "10001", "name": "Won't Do"},
        {"id": "10002", "name": "Duplicate"},
    ],
}

# The Comment field on a move's screen.
COMMENT: dict[str, object] = {
    "required": False,
    "schema": {"type": "comments-page", "system": "comment"},
    "name": "Comment",
    "key": "comment",
    "hasDefaultValue": False,
    "operations": ["add"],
}


@final
class FakeSite:
    def __init__(self) -> None:
        self.settings: Config = Config("me.atlassian.net", "WEB")
        self.people: list[dict[str, object]] = []
        self.me: dict[str, object] = self.person("me-1", "Ian Flanagan", "me@example.com")
        self.issues: dict[str, dict[str, object]] = {}
        self.names: dict[str, str] = {}
        self.schemas: dict[str, dict[str, object]] = {}
        """Each field's schema, as an issue read with expand=schema has it."""
        self.fields: dict[str, dict[str, object]] = {}
        """The fields every issue's edit screen, and every type's create screen, can set: each
        field's metadata by its id."""
        self.boards: list[dict[str, object]] = []
        self.sprints: dict[int, list[dict[str, object]]] = {}
        """Each board's active and future sprints, by the board's id."""
        self.comments: dict[str, list[dict[str, object]]] = {}
        self.web_links: dict[str, list[dict[str, object]]] = {}
        """Each issue's web links, as Jira's remote link endpoints show them."""
        self.web_link_ids: int = 0
        self.comment_ids: int = 10000
        self.attachment_ids: int = 10000
        self.worklogs: dict[str, list[dict[str, object]]] = {}
        self.watchers: dict[str, list[str]] = {}
        """Each issue's watchers' account ids."""
        self.watchers_hidden: bool = False
        """Whether Jira withholds the list of an issue's watchers, as from someone without
        permission to see them."""
        self.web_links_refused: bool = False
        """Whether Jira refuses to show web links, as on a site with issue linking turned off."""
        self.time_tracking: dict[str, float] = {
            "workingHoursPerDay": 8.0,
            "workingDaysPerWeek": 5.0,
        }
        self.moves: dict[str, list[str]] | None = None
        """The statuses each status can move to; None for any other."""
        self.screens: dict[str, dict[str, dict[str, object]]] = {}
        """The fields on the screen of the move to each status, by field id; a move to any other
        status has no screen."""
        self.resolution: dict[str, object] = RESOLUTION
        self.comment_field: dict[str, object] = COMMENT
        self.tokens_read: int = 0
        self.writes: list[tuple[str, str, object]] = []
        """Each request that changes something: its method, its path after /rest/api/3/, and
        its body."""
        self.searches: list[str] = []
        self.link_types: list[dict[str, object]] = LINK_TYPES
        self.links: int = 0
        self.issue_types: list[dict[str, object]] = ISSUE_TYPES
        self.priorities: list[str] = PRIORITIES
        self.components: list[str] | None = COMPONENTS
        self.versions: list[dict[str, object]] = VERSIONS
        self.filed: int = 0
        """The number of the last issue filed; the next is the next one not taken."""

    def person(
        self, account_id: str, name: str, email: str | None = None, **more: object
    ) -> dict[str, object]:
        person: dict[str, object] = {
            "accountId": account_id,
            "displayName": name,
            "accountType": "atlassian",
        }
        person |= {"active": True, **({"emailAddress": email} if email else {}), **more}
        self.people.append(person)
        return person

    def add(
        self,
        key: str,
        summary: str = "Scan skips symlinks",
        status: str = "To Do",
        **fields: object,
    ) -> dict[str, object]:
        self.issues[key] = {
            "summary": summary,
            "status": self.status(status),
            "issuetype": {"name": "Task"},
            "assignee": None,
            **fields,
        }
        self.comments[key] = []
        self.web_links[key] = []
        self.worklogs[key] = []
        self.watchers[key] = []
        return self.issues[key]

    def link(self, link_type: str, inward: str, outward: str) -> None:
        """Links the issues so that inward <link type's outward phrase> outward, as Jira does:
        each issue lists the link with the other one."""
        self.links += 1
        kind = next(t for t in self.link_types if t["name"] == link_type)
        link: dict[str, object] = {"id": str(20000 + self.links), "type": kind}
        _append(self.issues[inward], "issuelinks", link | {"outwardIssue": {"key": outward}})
        _append(self.issues[outward], "issuelinks", link | {"inwardIssue": {"key": inward}})

    def linked(self, key: str) -> list[str]:
        """The issue's links, as Jira shows them on it."""
        return [
            f"{text(at(link, 'type', 'outward'))} {text(at(link, 'outwardIssue', 'key'))}"
            if "outwardIssue" in link
            else f"{text(at(link, 'type', 'inward'))} {text(at(link, 'inwardIssue', 'key'))}"
            for link in mappings(self.issues[key].get("issuelinks"))
        ]

    def web_link(
        self, key: str, url: str, title: str, global_id: str | None = None
    ) -> dict[str, object]:
        """Links the issue to url, as Jira's remote link endpoint does: a link with global_id
        updated, replacing all of it, or else a new one."""
        link: dict[str, object] = {"object": {"url": url, "title": title}}
        if global_id is not None:
            link["globalId"] = global_id
        links = self.web_links[key]
        same = [
            i for i, found in enumerate(links) if global_id and found.get("globalId") == global_id
        ]
        if same:
            links[same[0]] = {"id": links[same[0]]["id"], **link}
            return links[same[0]]
        self.web_link_ids += 1
        links.append({"id": 10000 + self.web_link_ids, **link})
        return links[-1]

    def comment(
        self,
        key: str,
        body: Mapping[str, object],
        author: dict[str, object] | None = None,
        created: str = "",
    ) -> None:
        self.comment_ids += 1
        self.comments[key].append(
            {
                "id": str(self.comment_ids - 1),
                "author": author or self.me,
                "body": body,
                "created": created or "2026-10-13T09:00:00.000+0100",
            }
        )

    def issue_type(self, named: Mapping[str, object]) -> dict[str, object]:
        """The issue type named by its name or id, as Jira shows it on an issue."""
        return next(t for t in self.issue_types if named.items() <= t.items())

    def attach(self, key: str, name: str, content: bytes) -> dict[str, object]:
        self.attachment_ids += 1
        attachment: dict[str, object] = {
            "id": str(self.attachment_ids),
            "filename": name,
            "size": len(content),
            "mimeType": "application/octet-stream",
            "content": f"{SITE}/rest/api/3/attachment/content/{self.attachment_ids}",
        }
        _append(self.issues[key], "attachment", attachment)
        return attachment

    def upload(self, url: str, auth: str, name: str, content: bytes) -> object:
        if not url.endswith("/attachments"):
            raise AssertionError(f"Unexpected request: {url}")
        return self.send("POST", url, auth, {"file": (name, content)})

    @staticmethod
    def check_screen(
        screen: Mapping[str, Mapping[str, object]],
        body: Mapping[str, object],
        issue: Mapping[str, object],
    ) -> None:
        """Refuses a move as Jira does: one that sets a field not on its screen, or leaves out a
        required one without a default that the issue has no value for."""
        given = {**mapping(body.get("fields", {})), **mapping(body.get("update", {}))}
        for field in given:
            if field not in screen:
                raise Failure(
                    "Jira answered 400.",
                    f"{field}: Field '{field}' cannot be set. It is not on the appropriate"
                    + " screen, or unknown.",
                )
        for field, meta in screen.items():
            needed = meta["required"] and not meta["hasDefaultValue"] and field not in given
            if needed and (field == "comment" or not issue.get(field)):
                raise Failure("Jira answered 400.", f"{field}: {meta['name']} is required.")

    def worklog(
        self,
        key: str,
        time_spent: str,
        started: str,
        comment: object = None,
        author: dict[str, object] | None = None,
    ) -> None:
        """Logs time on the issue as Jira keeps it: the time spent also in seconds, by the site's
        working day and week."""
        day = self.time_tracking["workingHoursPerDay"] * 3600
        units = {"w": self.time_tracking["workingDaysPerWeek"] * day, "d": day, "h": 3600, "m": 60}
        spent = sum(int(part[1]) * units[part[2]] for part in _durations(time_spent))
        worklog: dict[str, object] = {
            "id": str(10000 + len(self.worklogs[key])),
            "author": author or self.me,
            "started": started,
            "timeSpent": time_spent,
            "timeSpentSeconds": int(spent),
        }
        self.worklogs[key].append(worklog | ({"comment": comment} if comment else {}))

    def estimate(self, duration: str) -> dict[str, object]:
        """An original estimate as Jira keeps it: in seconds, and written in the largest units of
        the site's working day and week, so that 8h is 1d."""
        day = int(self.time_tracking["workingHoursPerDay"] * 3600)
        units = {"w": int(self.time_tracking["workingDaysPerWeek"] * day), "d": day, "h": 3600}
        units["m"] = 60
        seconds = sum(int(part[1]) * units[part[2]] for part in _durations(duration))
        written: list[str] = []
        rest = seconds
        for unit, size in units.items():
            count, rest = divmod(rest, size)
            if count:
                written.append(f"{count}{unit}")
        return {"originalEstimate": " ".join(written) or "0m", "originalEstimateSeconds": seconds}

    def finds(self, jql: str, key: str, fields: Mapping[str, object]) -> bool:
        """Whether jql finds the issue with key and fields: jql being clauses joined by AND, of
        those jira searches by, then any ORDER BY, which is ignored."""
        for clause in jql.split(" ORDER BY ", maxsplit=1)[0].split(" AND "):
            name, operator, value = clause.split(" ", 2)
            if value.startswith('"'):
                value = text(decode(value.encode()))
            match name, operator:
                case "project", "=":
                    found = key.split("-", maxsplit=1)[0] == value
                case "statusCategory", "!=":
                    if value != "Done":
                        raise AssertionError(f"Unexpected JQL clause: {clause}")
                    found = at(fields, "status", "statusCategory", "key") != "done"
                case "labels", "=":
                    found = value in listed(fields.get("labels"))
                case "assignee", "=":
                    if value != "currentUser()":
                        raise AssertionError(f"Unexpected JQL clause: {clause}")
                    found = at(fields, "assignee", "accountId") == self.me["accountId"]
                case _:
                    raise AssertionError(f"Unexpected JQL clause: {clause}")
            if not found:
                return False
        return True

    @staticmethod
    def status(name: str) -> dict[str, object]:
        return {"name": name, "statusCategory": {"key": STATUSES[name]}}

    def send(self, method: str, url: str, _auth: str, body: object) -> object:
        parts = urllib.parse.urlsplit(url)
        if not f"{parts.scheme}://{parts.netloc}" == SITE:
            raise AssertionError(f"Unexpected request: {url}")
        # The Agile API's paths are under agile/, the platform API's under nothing.
        relative = parts.path.removeprefix("/rest/api/3/").replace("/rest/agile/1.0/", "agile/")
        path = [urllib.parse.unquote(p) for p in relative.split("/")]
        query = {name: values[0] for name, values in urllib.parse.parse_qs(parts.query).items()}
        if method != "GET":
            self.writes.append((method, "/".join(path), body))
        fields = mapping(at(body, "fields"))
        match method, path:
            case "GET", ["myself"]:
                return self.me
            case "POST", ["search", "jql"]:
                jql = text(at(body, "jql"))
                self.searches.append(jql)
                found = [(k, f) for k, f in self.issues.items() if self.finds(jql, k, f)]
                return {"issues": [{"key": k, "fields": f} for k, f in found]}
            case "GET", ["user", "search"]:
                wanted = query["query"].casefold()
                return [
                    p
                    for p in self.people
                    if wanted in text(p["displayName"]).casefold()
                    or wanted in text(p.get("emailAddress", "")).casefold()
                ]
            case "GET", ["project", space]:
                return {"id": "10000", "key": space}
            case "GET", ["priority", "search"]:
                if not query["projectId"] == "10000":
                    raise AssertionError(f"Unexpected request: {url}")
                start, size = int(query["startAt"]), int(query["maxResults"])
                values = [{"id": str(n), "name": name} for n, name in enumerate(self.priorities)]
                page = values[start : start + size]
                return {"values": page, "isLast": start + size >= len(values)}
            case "GET", ["project", space, "components"]:
                if self.components is None:
                    raise AssertionError(f"Unexpected request: {url}")
                return [{"id": str(n), "name": name} for n, name in enumerate(self.components)]
            case "GET", ["project", space, "versions"]:
                return [{"id": str(n), **version} for n, version in enumerate(self.versions)]
            case "POST", ["issue"]:
                space = text(at(fields, "project", "key"))
                self.filed += 1
                while f"{space}-{self.filed}" in self.issues:
                    self.filed += 1
                key = f"{space}-{self.filed}"
                given = {k: v for k, v in fields.items() if k != "project"}
                issue = self.add(key, text(given.get("summary")))
                issue.update({k: v for k, v in given.items() if k != "summary"})
                issue["issuetype"] = self.issue_type(mapping(given["issuetype"]))
                if "timetracking" in given:
                    estimate = text(at(given, "timetracking", "originalEstimate"))
                    issue["timetracking"] = self.estimate(estimate)
                return {"id": str(self.filed), "key": key}
            case "GET", ["configuration"]:
                return {
                    "timeTrackingEnabled": True,
                    "timeTrackingConfiguration": self.time_tracking,
                }
            case "GET", ["issue", "createmeta", _, "issuetypes"]:
                return {"issueTypes": self.issue_types, "total": len(self.issue_types)}
            case "GET", ["issue", "createmeta", _, "issuetypes", _]:
                metas = [{"fieldId": field, **meta} for field, meta in self.fields.items()]
                return {"fields": metas, "total": len(metas)}
            case "GET", ["agile", "board"]:
                return {"values": self.boards, "isLast": True}
            case "GET", ["agile", "board", board, "sprint"]:
                if not query["state"] == "active,future":
                    raise AssertionError(f"Unexpected request: {url}")
                return {"values": self.sprints.get(int(board), []), "isLast": True}
            case "GET", ["issueLinkType"]:
                return {"issueLinkTypes": self.link_types}
            case "POST", ["issueLink"]:
                for side in ("inwardIssue", "outwardIssue"):
                    if at(body, side, "key") not in self.issues:
                        raise api.NotFound("Jira answered 404.", "Issue does not exist.")
                self.link(
                    text(at(body, "type", "name")),
                    text(at(body, "inwardIssue", "key")),
                    text(at(body, "outwardIssue", "key")),
                )
                return {}
            case "DELETE", ["issueLink", link_id]:
                for issue in self.issues.values():
                    issue["issuelinks"] = [
                        link
                        for link in mappings(issue.get("issuelinks", []))
                        if link["id"] != link_id
                    ]
                return {}
            case _, ["issue", key, *_] if key not in self.issues:
                raise api.NotFound("Jira answered 404.", "Issue does not exist.")
            case "GET", ["issue", key]:
                return {
                    "key": key,
                    "fields": self.issues[key],
                    "names": self.names,
                    "schema": self.schemas,
                }
            case "GET", ["issue", key, "editmeta"]:
                return {"fields": self.fields}
            case "GET", ["issue", key, "remotelink"]:
                if self.web_links_refused:
                    raise api.Forbidden("Jira answered 403.", "Issue linking is disabled.")
                return self.web_links[key]
            case "POST", ["issue", key, "remotelink"]:
                link = self.web_link(
                    key,
                    text(at(body, "object", "url")),
                    text(at(body, "object", "title")),
                    global_id=as_text(at(body, "globalId")),
                )
                return {"id": link["id"], "self": url}
            case "PUT", ["issue", key, "remotelink", link_id]:
                links = self.web_links[key]
                found = next(i for i, link in enumerate(links) if str(link["id"]) == link_id)
                links[found] = {"id": links[found]["id"], **mapping(body)}
                return {}
            case "DELETE", ["issue", key, "remotelink", link_id]:
                self.web_links[key] = [
                    link for link in self.web_links[key] if str(link["id"]) != link_id
                ]
                return {}
            case "GET", ["issue", key, "comment"]:
                start, size = int(query["startAt"]), int(query["maxResults"])
                comments = self.comments[key]
                return {"comments": comments[start : start + size], "total": len(comments)}
            case "POST", ["issue", key, "comment"]:
                self.comment(key, mapping(at(body, "body")))
                return self.comments[key][-1]
            case "PUT" | "DELETE", ["issue", key, "comment", comment_id]:
                matching = [c for c in self.comments[key] if c["id"] == comment_id]
                if not matching:
                    raise api.NotFound("Jira answered 404.", "Comment does not exist.")
                if method == "DELETE":
                    self.comments[key].remove(matching[0])
                    return {}
                matching[0]["body"] = at(body, "body")
                return matching[0]
            case "POST", ["issue", key, "attachments"]:
                name, content = listed(at(body, "file"))
                if not isinstance(content, bytes):
                    raise TypeError(f"Unexpected upload: {body}")
                return [self.attach(key, text(name), content)]
            case "GET", ["issue", key, "worklog"]:
                start, size = int(query["startAt"]), int(query["maxResults"])
                worklogs = self.worklogs[key]
                return {"worklogs": worklogs[start : start + size], "total": len(worklogs)}
            case "POST", ["issue", key, "worklog"]:
                self.worklog(
                    key,
                    text(at(body, "timeSpent")),
                    text(at(body, "started")),
                    at(body, "comment"),
                )
                if query.get("adjustEstimate") == "new":
                    tracking = mapping(self.issues[key].get("timetracking"))
                    self.issues[key]["timetracking"] = tracking | {
                        "remainingEstimate": query["newEstimate"]
                    }
                return self.worklogs[key][-1]
            case "GET", ["issue", key, "watchers"]:
                watchers = [p for p in self.people if p["accountId"] in self.watchers[key]]
                answer: dict[str, object] = {
                    "isWatching": self.me["accountId"] in self.watchers[key]
                }
                answer["watchCount"] = len(watchers)
                return answer | ({} if self.watchers_hidden else {"watchers": watchers})
            case "POST", ["issue", key, "watchers"]:
                self.watchers[key].append(text(body))
                return {}
            case "DELETE", ["issue", key, "watchers"]:
                self.watchers[key].remove(query["accountId"])
                return {}
            case "GET", ["issue", key, "transitions"]:
                current = text(at(self.issues[key], "status", "name"))
                targets = (
                    [s for s in STATUSES if s != current]
                    if self.moves is None
                    else self.moves.get(current, [])
                )
                if not query.get("expand") == "transitions.fields":
                    raise AssertionError(f"Unexpected request: {url}")
                return {
                    "transitions": [
                        {
                            "id": str(list(STATUSES).index(t)),
                            "name": f"Go {t}",
                            "to": {"name": t, "statusCategory": {"key": STATUSES[t]}},
                            "hasScreen": t in self.screens,
                            "fields": self.screens.get(t, {}),
                        }
                        for t in targets
                    ]
                }
            case "POST", ["issue", key, "transitions"]:
                target = list(STATUSES)[int(text(at(body, "transition", "id")))]
                self.check_screen(self.screens.get(target, {}), mapping(body), self.issues[key])
                self.issues[key]["status"] = self.status(target)
                self.issues[key].update(fields)
                for change in mappings(at(body, "update", "comment")):
                    self.comment(key, mapping(at(change, "add", "body")))
                return {}
            case "PUT", ["issue", key]:
                self.edit(key, fields, mapping(at(body, "update")))
                return {}
            case "PUT", ["issue", key, "assignee"]:
                account = at(body, "accountId")
                self.issues[key]["assignee"] = next(
                    (p for p in self.people if p["accountId"] == account), None
                )
                return {}
            case _:
                raise AssertionError(f"Unexpected request: {method} {url}")

    def edit(self, key: str, fields: dict[str, object], update: dict[str, object]) -> None:
        """Edits the issue as Jira does: setting fields, and making update's changes."""
        issue = self.issues[key]
        issue.update(fields)
        if "issuetype" in fields:
            issue["issuetype"] = self.issue_type(mapping(fields["issuetype"]))
        if fields.get("timetracking"):
            # Set as a field, time tracking is replaced whole.
            estimate = text(at(fields, "timetracking", "originalEstimate"))
            issue["timetracking"] = self.estimate(estimate)
        labels = listed(issue.get("labels"))
        for change in mappings(update.get("labels")):
            if "add" in change and change["add"] not in labels:
                labels.append(change["add"])
            if "remove" in change and change["remove"] in labels:
                labels.remove(change["remove"])
        issue["labels"] = labels
        for name in NAMED_LISTS:
            values = listed(issue.get(name))
            for change in mappings(update.get(name)):
                if "add" in change and change["add"] not in values:
                    values.append(change["add"])
                if "remove" in change:
                    values.remove(change["remove"])
            issue[name] = values
        for change in mappings(update.get("timetracking")):
            estimate = text(at(change, "edit", "originalEstimate"))
            issue["timetracking"] = mapping(issue.get("timetracking")) | self.estimate(estimate)


def _append(fields: dict[str, object], name: str, value: object) -> None:
    """Adds value to the list under name in fields, starting one when there's none."""
    fields[name] = [*listed(fields.get(name)), value]


def _durations(duration: str) -> list[re.Match[str]]:
    """Each count and unit in a duration as Jira writes it, such as 1h 30m."""
    return list(re.finditer(r"(\d+)([wdhm])", duration))
