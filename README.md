# youtubePlaylistExtractor

Paste a YouTube playlist link, get every video's title and link in playlist
order, and copy all the links at once. It is one static file, `index.html`: no
backend, no build step, no external scripts, no analytics.

## How it works

| | Without a key (default) | With your own API key (optional) |
|---|---|---|
| Video list | YouTube's embedded player | YouTube Data API v3 |
| Titles | YouTube's public oEmbed endpoint | Included in the API response |
| Limit | First 200 videos | Whole playlist |

Requests go straight from the visitor's browser to YouTube, so there is no
shared server for YouTube to block. To avoid being throttled, titles are fetched
four at a time, cached in the browser, and retried with increasing delays. The
links appear first and do not depend on the titles.

Videos you open are marked in the list. That record stays in your browser.

Private playlists are not supported. The keyless mode relies on the messages
YouTube's player exchanges with its own IFrame API script. YouTube does not
document that format and could change it.

## API key

Only needed for playlists longer than 200 videos. In the
[Google Cloud console](https://console.cloud.google.com/), enable **YouTube Data
API v3**, create an API key, and restrict it to that API and to the website you
open the page from (for example `https://vigneshbytes.github.io/*`). Never commit
a key: everything in this repository is public.

## Host it on GitHub Pages

Repository **Settings → Pages → Deploy from a branch**, then choose `main` and
`/ (root)`. The page is served at
`https://vigneshbytes.github.io/youtubePlaylistExtractor/`.

## Develop

Open the page through a web server; YouTube's player does not work from a file
on disk.

```bash
python3 -m http.server 8000
```

```bash
npx html-validate@11.30.0 index.html
```

## License

[MIT](LICENSE)
