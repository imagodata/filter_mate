"""Bounded, cancellable discovery of public sources and QGIS resources."""
import json
import re
from urllib.parse import quote, urlencode, urlsplit
from xml.etree import ElementTree  # nosec B405 - the parser target rejects DTDs before processing declarations

from ...core.agent.preoffer import plain
from ...core.agent.source_search import (MAX_BYTES, MAX_RESULTS, TIMEOUT_MS, SourceSearchError,
                                         parse_search_results, processing_github_query, processing_search_link,
                                         qgis_plugin_url, search_url)
from .bounded_http import HttpFailure, fetch


def _search_pages(query, limit):
    url = search_url(query)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 8:
        raise SourceSearchError('limit is an integer from 1 to 8')
    content = _catalogue_reply(url, 'text/html')
    return {'provider': 'DuckDuckGo', 'query': query.strip(), 'search_url': url,
            'results': parse_search_results(content, limit)}


def search_data_sources(query, limit=5):
    answer = _search_pages(query, limit)
    answer['note'] = ('Unverified candidate pages. Result sites were not visited, added or enabled. '
                      'Verify the service before adding it.')
    return answer


def search_skills(query, limit=5):
    answer = _search_pages(query, limit)
    for row in answer['results']:
        row.pop('kind_hint', None)
    answer['note'] = ('Unverified skill candidates. Result sites were not visited. No skill was installed or loaded; '
                      'compatibility, license and instructions still need review.')
    return answer


def _catalogue_reply(url, accept, max_bytes=MAX_BYTES):
    try:
        reply = fetch(url, max_bytes=max_bytes, timeout_ms=TIMEOUT_MS,
                      headers={'Accept': accept, 'User-Agent': 'FilterMate-QGIS-plugin'})
    except HttpFailure as exc:
        raise SourceSearchError(str(exc)) from None
    if reply.status != 200:
        raise SourceSearchError(f'The search service answered HTTP {reply.status}.')
    return reply.content


def _rows(url, key):
    content = _catalogue_reply(url, 'application/json')
    try:
        rows = json.loads(content)[key]
    except (ValueError, KeyError, TypeError):
        raise SourceSearchError('The catalogue returned an unreadable response.') from None
    if not isinstance(rows, list):
        raise SourceSearchError('The catalogue returned an unreadable list.')
    return [row for row in rows if isinstance(row, dict)]


def _text(value, limit=350):
    return ' '.join(re.sub(r'<[^>]+>', ' ', str(value or '')).split())[:limit]


def _public_link(value, host):
    if not isinstance(value, str) or len(value) > 2000 or any(ord(char) < 33 for char in value):
        return None
    try:
        url = urlsplit(value)
        if url.scheme == 'https' and url.netloc == host:
            return url
    except ValueError:
        pass
    return None


def _rank(candidates, query, limit):
    terms = set(re.findall(r'\w+', plain(query)))
    scored = []
    for row in candidates:
        title = plain(row['title'])
        text = plain(row['description'])
        score = sum(3 if term in title else int(term in text) for term in terms)
        if score:
            scored.append((score, row))
    return [row for _score, row in sorted(scored, key=lambda item: (-item[0], item[1]['title'].casefold()))[:limit]]


class _PluginIndexTree(ElementTree.TreeBuilder):
    def doctype(self, _name, _public_id, _system_id):
        raise SourceSearchError('The QGIS plugin catalogue contains an unexpected document type.')


def _qgis_plugins():
    from qgis.core import Qgis

    version = Qgis.QGIS_VERSION_INT
    url = f'https://plugins.qgis.org/plugins/plugins.xml?qgis={version // 10000}.{version // 100 % 100}'
    content = _catalogue_reply(url, 'application/xml', 16 * 1024 * 1024)
    parser = ElementTree.XMLParser(target=_PluginIndexTree())  # nosec B314 - rejects the DTD at its opening declaration
    try:
        parser.feed(content)
        index = parser.close()
    except ElementTree.ParseError:
        raise SourceSearchError('The QGIS plugin catalogue could not be read.') from None
    if index.tag != 'plugins':
        raise SourceSearchError('The QGIS plugin catalogue returned an unexpected document.')
    entries = sorted(index.findall('pyqgis_plugin'), reverse=True,
                     key=lambda node: (node.findtext('experimental', '').lower() != 'true',
                                       node.findtext('update_date', '')))
    seen = set()
    for node in entries:
        if node.findtext('deprecated', '').lower() == 'true':
            continue
        link = _public_link(node.findtext('download_url'), 'plugins.qgis.org')
        path = re.match(r'^/plugins/([A-Za-z0-9_.-]+)/version/', link.path) if link else None
        if path and path[1] not in seen and (page := qgis_plugin_url(path[1])):
            seen.add(path[1])
            yield {'title': _text(node.get('name')), 'url': page,
                   'description': _text(' '.join(node.findtext(field, '') for field in ('description', 'tags', 'about'))),
                   'plugin_id': path[1], 'version': _text(node.get('version'), 40),
                   'publisher': _text(node.findtext('author_name'), 120),
                   'qgis_min': _text(node.findtext('qgis_minimum_version'), 40),
                   'qgis_max': _text(node.findtext('qgis_maximum_version'), 40),
                   'dependencies': _text(node.findtext('external_dependencies')), 'verified': False}


def _hub_resources():
    url = 'https://hub.qgis.org/api/v1/resources/?limit=1000&format=json'
    for row in _rows(url, 'results'):
        kind = row.get('resource_type')
        if kind in ('Model', 'ProcessingScript') and _public_link(row.get('file'), 'hub.qgis.org'):
            yield {'title': _text(row.get('name')), 'url': row['file'], 'description': _text(row.get('description')),
                   'resource_type': kind, 'dependencies': _text(row.get('dependencies')), 'verified': False}


def _github_projects(query, limit):
    url = 'https://api.github.com/search/repositories?' + urlencode({'q': processing_github_query(query), 'per_page': limit})
    for row in _rows(url, 'items'):
        if _public_link(row.get('html_url'), 'github.com'):
            yield {'title': _text(row.get('full_name')), 'url': row['html_url'],
                   'publisher': _text(str(row.get('full_name') or '').partition('/')[0], 120),
                   'description': _text(row.get('description')), 'verified': False}


def search_processing_extensions(query, limit, source):
    """Find extension candidates and check the returned QGIS plugin IDs locally."""
    search_link = processing_search_link(query, source)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_RESULTS:
        raise SourceSearchError('limit is an integer from 1 to 8')
    if source == 'github':
        results = list(_github_projects(query.strip(), limit))[:limit]
    else:
        candidates = _qgis_plugins() if source == 'qgis_plugins' else _hub_resources()
        results = _rank(candidates, query, limit)
    note = ('Candidates from public metadata. No result or artifact was opened. '
            'Review compatibility, dependencies, license and Processing outputs before installation.')
    if source == 'qgis_plugins' and results:
        from ..public_api.processing_tools import python_plugin_registry

        known, loaded = python_plugin_registry()
        for row in results:
            plugin_id = row['plugin_id']
            row['local_plugin'] = {'listed': plugin_id in known, 'loaded': plugin_id in loaded}
            row['citation'] = f'[{plugin_id}]({row["url"]})'
        note = ('Use the citation field for each recommended plugin. Local plugin states describe this QGIS session. '
                + note)
    return {'source': source, 'query': query.strip(), 'search_url': search_link, 'results': results, 'note': note}


def search_geospatial_references(query, limit, kind):
    """Find public documentation sources without fetching the resulting publications or code."""
    search_url(query)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_RESULTS:
        raise SourceSearchError("limit is an integer from 1 to 8")
    if kind == "software":
        url = "https://api.github.com/search/repositories?" + urlencode(
            {"q": f"{query.strip()} in:name,description,readme", "per_page": limit})
        results = [{"title": _text(row.get("full_name")), "url": row["html_url"], "kind": kind,
                    "description": _text(row.get("description"))}
                   for row in _rows(url, "items") if _public_link(row.get("html_url"), "github.com")]
    elif kind == "publication":
        url = "https://api.crossref.org/works?" + urlencode({"query.bibliographic": query.strip(), "rows": limit})
        content = _catalogue_reply(url, "application/json")
        try:
            items = json.loads(content)["message"]["items"]
        except (ValueError, KeyError, TypeError):
            raise SourceSearchError("Crossref returned an unreadable response.") from None
        if not isinstance(items, list):
            raise SourceSearchError("Crossref returned an unreadable list.")
        results = []
        for item in items:
            if not isinstance(item, dict):
                continue
            titles = item.get("title")
            doi = item.get("DOI", "")
            if isinstance(titles, list) and titles and isinstance(doi, str) and re.fullmatch(r"10\.\d{4,9}/\S{1,160}", doi):
                row = {"title": _text(titles[0]), "url": "https://doi.org/" + quote(doi, safe="/"),
                       "kind": kind, "description": _text(item.get("publisher"))}
                authors = item.get("author")
                if isinstance(authors, list):
                    names = [_text(" ".join(filter(None, (_text(author.get("given")), _text(author.get("family"))))))
                             for author in authors[:3] if isinstance(author, dict)]
                    if any(names):
                        row["author"] = ", ".join(filter(None, names))[:120]
                issued = item.get("issued")
                days = issued.get("date-parts") if isinstance(issued, dict) else None
                if isinstance(days, list) and days and isinstance(days[0], list) and days[0] and type(days[0][0]) is int:
                    row["year"] = str(days[0][0])
                results.append(row)
    else:
        raise SourceSearchError("Choose publication or software.")
    return {"query": query.strip(), "kind": kind, "results": results[:limit],
            "note": "Candidate references from repository or publication metadata. No file was opened."}
