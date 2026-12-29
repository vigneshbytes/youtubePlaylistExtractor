# youtubePlaylistExtractor

Paste a YouTube playlist link, get every video's title and link in playlist
order, and copy the links all at once or in sets of 20. It is one static file, `index.html`: no
backend, no build step, no external scripts, no analytics.

## How it works

| | Without a key (default) | With your own API key (optional) |
|---|---|---|
| Video list | YouTube's embedded player | YouTube Data API v3 |
| Titles | YouTube's public oEmbed endpoint | Included in the API response |
| Limit | First 200 videos | Whole playlist |

Requests go straight from the visitor's browser to YouTube, so there is no
shared server for YouTube to block. To avoid being throttled, titles are fetched
four at a time, cached in the browser for 30 days, and retried with increasing
delays. The
links appear first and do not depend on the titles.

Videos you open are marked in the list. That record stays in your browser.

## Copying

- **All at once** copies every link in one click.
- **In sets of 20** gives each set its own block. Black blocks are still to copy,
  grey ones with a tick are copied, and the red outline marks the next one. The
  last set holds whatever is left. Sets can be copied in any order, and again.

Copied sets are remembered in your browser for the last 20 playlists, so a reload
keeps your place. If a set gains a new video, it is offered again. Playlists of 20
videos or fewer only show the first option.

Private playlists are not supported. The keyless mode relies on the messages
YouTube's player exchanges with its own IFrame API script. YouTube does not
document that format and could change it.

## API key

Only needed for playlists longer than 200 videos. In the
[Google Cloud console](https://console.cloud.google.com/), enable **YouTube Data
API v3**, create an API key, and restrict it to that API and to the website you
open the page from (for example `https://vigneshbytes.github.io/*`). Never commit
a key: everything in this repository is public.

"Remember in this browser" saves the key unencrypted in the browser. Every page
under the same `github.io` address can read it, so only use it on a site whose
pages you trust.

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

Check the HTML and run the tests, which open the page in a real browser with
YouTube's responses faked. They also run on GitHub in Chromium, Firefox and
WebKit (Safari's engine) on every push.

```bash
npm install
```

```bash
npx playwright install chromium
```

```bash
npm run lint && npm test
```

`index.html` is the whole app. `preview.png` is only used for link previews.

## Planned

A [SurfSense](https://github.com/MODSetter/SurfSense) plugin with the same
features. SurfSense takes custom plugins as the address of an MCP server speaking
Streamable HTTP. A server has no browser to run YouTube's player in, so it needs
the Data API or another source for the video list.

## License

[MIT](LICENSE)
