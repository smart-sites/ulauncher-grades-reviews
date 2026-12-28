# Grades.com Reviews for Ulauncher

See your star rating, review count and the reviews that need a reply for each of your businesses on [Grades.com](https://www.grades.com), right from [Ulauncher](https://ulauncher.io) on Linux.

![Sample drawing of the extension's results](images/preview-sample.png)

_Sample drawing made from the extension's real output with sample businesses. It is not a screen capture of Ulauncher._

## What it does

Type `gr` (you can change the keyword):

- **Top line** (when you have more than one business): how many reviews need a reply across all of them.
- **One line per business:** `★ 4.7 from 1,234 reviews · 3 need a reply · New York`.
- Type more to filter by business name, location nickname or city, for example `gr midtown`.
- **Enter** opens the business's reviews in the [Grades.com dashboard](https://my.grades.com). **Alt+Enter** opens just the reviews that need a reply.

The extension is read-only. It never posts, replies or contacts anyone.

## Install

1. In Ulauncher, open **Preferences > Extensions > Add extension** and paste:
   ```
   https://github.com/smart-sites/ulauncher-grades-reviews
   ```
2. Create a Grades.com API key with the `companies:read` and `reviews:read` scopes in the dashboard under **Reviews MCP**: <https://my.grades.com/connect>.
3. Paste the key into the extension's **Grades.com API key** preference. Ulauncher keeps preferences in a file in your home folder (`~/.config/ulauncher/`), so use a read-only key.

Requires Ulauncher 5 (extension API v2). Python 3 standard library only, nothing to install.

## Preferences

| Preference | Default | What it does |
|:-|:-|:-|
| Keyword | `gr` | Opens the extension. |
| Grades.com API key | empty | Your key (`gk_live_...`). Never printed or logged. |
| Most businesses to show | `20` | 1 to 50. |

Results are cached for two minutes in `~/.cache/ulauncher-grades-reviews/` (the file name is a hash; the key is not stored there). Each refresh makes one request for the business list and two per business, using the [Grades.com Reviews API](https://app.grades.com/openapi.json):

- `GET /api/v1/companies`
- `GET /api/v1/companies/{uuid}/stats` (average rating and review count)
- `GET /api/v1/companies/{uuid}/reviews?needs_reply=true&limit=1&include_total_quantity=true` (reviews that need a reply)

## Errors

- No key: a line that opens the page where you create one.
- Key refused, rate limited or Grades.com unreachable: one line with a short reason.
- One business cannot be read (for example a missing scope): the others still show, and that business says why.

## Tests

The tests run against a local fake Grades.com API and a stand-in for the Ulauncher API, so no key, no network and no Ulauncher are needed:

```bash
python3 -m unittest discover -s tests -v
```

`GRADES_API_BASE` points the extension at another API base URL (only `https://`, or `http://` on localhost for tests). `python3 tools/render_preview.py` redraws the sample image (needs Pillow).

## Links

- Grades.com: <https://www.grades.com>
- Reviews API: <https://app.grades.com/openapi.json>
- Reviews MCP: <https://github.com/smart-sites/grades-reviews-mcp>

## License

MIT
