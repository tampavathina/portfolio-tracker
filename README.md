# Tarun's portfolio tracker

My trades and why I made them.

**[See the live site](https://tampavathina.github.io/portfolio-tracker/)**

My broker shows me what I bought and how it did. It doesn't show me why I bought it, or whether my reasoning held up. I built this to keep track of that part.

## What's on it
- **Portfolio:** my return next to the S&P 500 (through the ETF ZSP), what I hold, what I've closed, and my thoughts on how it's going.
- **A page for each investment:** a price chart with my buys and sells marked, the reason for each one, how my thesis changed, and what would make me sell.
- **Journal:** every decision and thesis by date.

I score each closed trade twice: once on the decision and once on the result. A bad decision can still make money, and a good one can lose it.

I started the site in December 2026, so I wrote most of the reasons for earlier trades looking back. Those are marked, so you can tell them apart from reasons I wrote at the time.

## How it works
```
broker export  ─┐
my journal     ─┼─> build.py ─> site/data.json ─> the site
daily prices   ─┘
```

- `build.py` turns the export into positions and works out returns, including dividends, options and US dollar trades. If something doesn't add up, such as a deposit it doesn't recognize, it stops instead of guessing.
- The site is plain HTML, CSS and JavaScript, with no framework and no server. Prices come from Yahoo Finance and update when I rebuild.
- GitHub Pages publishes the `site` folder on every push.

The rules for every calculation are in [DATA_FORMAT.md](DATA_FORMAT.md).

## Keeping my data private
The site only shows percentages and market prices. My broker export, deposits and full journal stay in a separate folder that isn't part of this repo.

A [leak check](tools/leak_check.py) runs before every commit and push. It looks for spreadsheets, share counts, cash amounts and email addresses, and blocks the commit or push if it finds any. Before a push, it checks every past commit too.

## Run it yourself
You'll need Python 3. To open the site on your computer:

```
python -m http.server 8000 --directory site
```

Then go to http://localhost:8000.

To run the tests, which use made-up trades:

```
pip install pyyaml tzdata
python -m unittest discover -s tests
```

`build.py` needs my private files, so it won't run from this repo alone.

## How I built it
I built this with [Claude Code](https://claude.com/claude-code). I decided what it should do, what to show and how to judge a trade, and used AI to write the code.

Nothing here is investment advice.
