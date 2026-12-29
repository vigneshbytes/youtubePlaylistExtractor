# youtubePlaylistExtractor

A single-page web app that lists every video in a public or unlisted YouTube
playlist and exports it as CSV, JSON or plain links. It is one static file,
`index.html`: no backend and no build step.

## Use it

1. In the [Google Cloud console](https://console.cloud.google.com/), create a
   project, enable **YouTube Data API v3** and create an API key.
2. Restrict the key to YouTube Data API v3 and to the website you open the page
   from (for example `https://vigneshbytes.github.io/*`).
3. Open the page, paste the key and a playlist link, and press **Extract**.

The key is sent only to Google. It is kept in your browser only if you tick
"Remember key". Never commit a key to this repository: everything here is public.

## Host it on GitHub Pages

Repository **Settings → Pages → Deploy from a branch**, then choose `main` and
`/ (root)`. The page is served at
`https://vigneshbytes.github.io/youtubePlaylistExtractor/`.

## Develop

```bash
python3 -m http.server 8000
```

```bash
npx html-validate@11.30.0 index.html
```

## License

[MIT](LICENSE)
