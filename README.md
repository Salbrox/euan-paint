# Euan Paint

A fullscreen painting app for toddlers. Big buttons, bright colours, silly
sounds, and no easy way out.

## What it does

| Do this | And this happens |
| --- | --- |
| Scroll the mouse wheel | Changes colour. Plays a note, then says the colour's name out loud. The list wraps round forever. |
| Left (or middle) click and drag | Paints with the current tool |
| Right click | Switches to stamps; right click again for the next stamp |
| Press any key | A random shape pops up somewhere on the page (with the text tool on, it types instead) |
| Lost the pointer? Wiggle the mouse | The pointer pops up big for a moment. Near the screen edges it also sends out rainbow ripples so it's easy to spot. |

The page sits in a wooden paintbox. Square blocks are tools: the one in use
stands up out of the tray, ringed in the current colour. Round buttons (size,
undo and the bin) do something straight away.

**Toolbar (left):**

- **Brush**: paints in the current colour.
- **Rainbow star**: a smiling gold star that paints a rainbow behind it,
  leaving twinkles and tinkly sounds. Every few seconds a burst of sparkles
  races along one of the rainbows.
- **Railway**: lays down train track (wooden sleepers and steel rails) wherever
  you draw, with a tunnel at each end. One train with rainbow carriages tours
  all the tracks: it goes into a tunnel and comes out of a tunnel on the next
  track, as if the tunnels were joined underground. A newly drawn track is
  where it goes next. The train drives over the picture but isn't painted into
  it, so it doesn't show up in saved pictures.
- **Musical notes**: each tap on the page adds the next note of the scale (do,
  re, mi, fa, so, la, ti, do, then round again) and plays it. Every note has
  its own colour and a smiley face. Tap a note to hear it again, or drag across
  several to play them like a xylophone. The eraser rubs notes out, undo takes
  them back, and they're included in saved pictures.
- **Glitter**: scatters twinkly sparkles and gold glitter in the current colour.
- **Text** (the **A** with a cursor): typing mode, like the text tool in
  Windows Paint. Tap the page to start a line of typing there, or drag out a
  box to type in. Letters come out big and in the current colour (small
  letters, or capitals with Shift or Caps Lock),
  and each one plays a note and is said out loud. Words wrap at the edge of the
  box, Enter starts a new line and Backspace rubs out the last letter. Changing
  the colour or size while typing changes the whole box. Tapping somewhere else,
  or picking another tool, paints the text into the picture; Undo then takes the
  whole box back. While typing mode is on, keys type instead of stamping shapes.
- **Bucket**: tap inside a shape to fill it with colour. The paint spreads out
  in a ripple from where you tapped.
- **Eraser**: rubs out.
- **Size**: switches between small, medium and big. It changes the brush,
  rainbow star, railway (and its train), eraser, stamps and text. Glitter and the
  bucket have no size, so if one of those is picked, tapping Size picks the
  brush instead (small children often press it wanting to paint). The brush
  button gives a little bounce so you can see what happened.
- **Undo** (curly blue arrow): takes back the last thing done. Press it again
  to go further back, up to 20 steps. It can even bring back a page that was
  cleared with the bin.
- **Bin**: clears the page. The picture is saved first, so nothing is lost.

**Stamps (right):** star, heart, smiley, flower, sun, fish, car, train,
butterfly and rocket. They come out in the current colour with a pop and
confetti, then each one puts on a little show with its own noise: the rocket
fires its engine and lifts off, the car revs and drives with its wheels turning,
the fish swims and blows bubbles, the heart beats. After a second or so it
settles into the picture. Drag to leave a trail of them.

**Seasonal stamps:** at special times of year a second column of stamps appears
on a tray of its own, each with its own sound. The everyday stamps stay where
they always are, and pressing keys can pop up the seasonal shapes too.

| Season | When | Stamps |
| --- | --- | --- |
| New Year | 26 December to 2 January | firework, clock, party hat, balloon, party popper |
| St Patrick's Day | 11 to 17 March | shamrock, pot of gold, green hat, harp, horseshoe |
| Easter | two weeks before Easter Sunday, to Easter Monday | egg, chick, bunny, lamb, basket |
| Halloween | 15 to 31 October | pumpkin, ghost, bat, witch's hat, cat |
| Christmas | 1 to 25 December | tree, snowman, present, candy cane, jingle bell |

If St Patrick's Day and Easter overlap, St Patrick's Day goes first.

**Colours (bottom):** 14 pans of paint. Click one, or just scroll.

## Setup

You need Python 3, `pygame-ce` (or `pygame`) and `numpy`. The app still runs
without numpy, but has no sound and the bucket does nothing.

```bash
pip install pygame-ce numpy
```

Speaking the colour names uses `spd-say`, which comes with Ubuntu. If it's
missing, the app just doesn't speak.

To add Euan Paint to your app menu:

```bash
./install.sh
```

Or run it directly:

```bash
python3 euan_paint.py
```

### Windows

To make a stand-alone `Euan Paint.exe` (no Python needed on the PC that runs it):

1. On a Windows PC, install Python 3 from python.org and tick
   **"Add python.exe to PATH"**. This is only needed for the build.
2. Copy this folder over and double-click **`build_windows.bat`**. It downloads
   what it needs and takes a minute or two.
3. The finished app is `dist\Euan Paint.exe` (about 40 MB). Copy it anywhere,
   then right-click it to pin it to Start or the taskbar.

On Windows, colour names aren't spoken (that uses Linux's `spd-say`).
Everything else works the same, including the exit combo. The Windows key and
Alt+Tab are blocked while it runs, but Ctrl+Alt+Del always works (no app can
block it). The first launch can take a few seconds while the exe unpacks.

## For grown-ups

**To exit: hold Ctrl + Shift + Q, and nothing else, for 3 seconds.** A ring
fills up on screen while you hold. If you let go early, nothing happens.
Forgot the combo? Press **Esc** and a reminder pops up for a few seconds.

**Ctrl + Z** undoes, the same as the undo button.

**Volume keys** on the keyboard work while the app is running, with a little
volume bar at the top of the screen. (The app holds onto the keyboard so Euan
can't escape, which means the desktop never sees those keys, so the app changes
the volume itself. On Linux it uses `wpctl`, `pactl` or `amixer`, whichever is
installed.) Volume and media keys never stamp shapes.

**Toddler-proofing:**

- It runs fullscreen and keeps hold of the mouse and keyboard.
- Closing the window (Alt+F4 and similar) is ignored.
- Ordinary keys only stamp shapes.
- **GNOME:** the first time it runs, GNOME asks whether Euan Paint may
  *inhibit shortcuts*. Choose **Allow**, so the Super key and Alt+Tab stay
  inside the app.
- **Not blocked:** an app can't stop Ctrl+Alt+F1–F12 (switching to a text
  console) or the power button.

**Saved pictures** go to `~/Pictures/Euan Paint/`. The current picture is
saved whenever the page is cleared and when the app exits, but only if
something was drawn.

**Options:**

| Flag | Effect |
| --- | --- |
| `--windowed` | Opens in a normal window you can close, for trying things out |
| `--no-sound` | No sound effects |
| `--no-voice` | Doesn't say colour names |
| `--season NAME` | Shows one season's stamps whatever the date: `newyear`, `stpatricks`, `easter`, `halloween` or `christmas`. `off` hides them; `auto` (the default) goes by the date |
| `--make-icon FILE.png` | Writes the app icon to a file and exits (used by `install.sh`) |

## Troubleshooting

- **The Super key or Alt+Tab still escapes.** You may have chosen "Deny" at the
  shortcuts prompt. Run the app from a terminal with
  `SDL_VIDEODRIVER=wayland python3 euan_paint.py`. If it still escapes, check
  Settings → Apps → Euan Paint for the shortcuts permission.
- **No sound.** Check that numpy is installed. The reason sound is off is
  printed in the terminal.
- **Stuck and the exit combo doesn't work.** Switch to a console with
  Ctrl+Alt+F3, log in, and run `pkill -f euan_paint.py`. Then go back with
  Ctrl+Alt+F2 (on some setups it's F1).
