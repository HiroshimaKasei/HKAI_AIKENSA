# AIKENSA user manual — for workers

## Introduction {#intro}

AIKENSA (AI inspection) checks the clips of weatherstrips with cameras and AI. You place the part on the jig and press the inspect button: the cameras take a picture of the part, and the software judges the number of clips, their types and the pitch (distance between clips) by itself.

This manual is for the workers who inspect parts on the line. A normal day goes like this:

1. Start AIKENSA ([Start and quit](#start))
2. Check that everything at the top of the screen is green ([The screen](#screen))
3. Do the daily check ([Daily check](#daily-check))
4. Choose the part to inspect ([Select part](#select-part))
5. Inspect ([Inspection](#inspection))
6. Look at the results when needed ([Results](#results), [Dashboard](#dashboard))
7. Quit AIKENSA at the end of the work

> [!IMPORTANT] Do not use the Engineering menu
> The "Engineering" part of the left menu (Setup, Parts & recipes, Calibration, Settings and so on) is for engineers. Workers only use the five "Production" screens. If something is unclear, call an engineer. On a locked station the menu only shows "Engineering mode", which needs a password.

## Start and quit {#start}

### Start

1. Switch the PC on.
2. Double-click the **AIKENSA** icon on the Desktop (not needed on a PC where AIKENSA starts by itself).
3. A small, minimised black window (the server) and the full-screen AIKENSA window open.

> [!WARNING] Do not close the black window
> The minimised black window is AIKENSA itself. Closing it stops AIKENSA.

- The part, the employee number and the PPMS chosen last time are still there.
- Right after the start, the first inspection may wait a little while the AI models get ready. After that, one inspection takes about one second.

### Quit

![The quit dialog](img/w-quit.jpg "small")

1. Press the red **Quit** button at the top right.
2. When "Quit AIKENSA?" appears, press **Quit**.
3. "AIKENSA has stopped" appears and the window closes.

- Counters and results are saved: they are not lost when you quit.
- You cannot quit during an inspection. If you see "An inspection is running. Press again when it has finished.", wait a moment and press again.
- To start again, double-click the AIKENSA icon on the Desktop.

## The screen {#screen}

![The AIKENSA screen](img/w-screen.jpg)

The screen has three parts:

1. **Header** (top): date and time, connection states, the manual, the language switch and the Quit button
2. **Menu** (left): switches between screens
3. **Work area** (right): the screen you chose

### Header

![Header](img/w-header.jpg)

1. **Inspection Software**: move the mouse over it to see this PC's station name.
2. **Date and time**: today's date (weekday) and the time now, from this PC's clock. Shown on every screen.
3. **Server**: the link to AIKENSA itself. "Connected" (green) is normal.
4. **I/O**: the link to the PLC (inspect button). "Connected" (green) is normal.
5. **cam1 / cam2**: the cameras. "Running" (green) is normal. Three or more are shown as one, such as "Cameras 8".
6. **Manual**: opens this manual, at the part about the screen you are on.
7. **日本語 / EN / ID**: switches the language of the screen (Japanese, English, Indonesian).
8. **Quit**: quits AIKENSA.

An orange **Lock** button is there only while an engineer has unlocked the engineering screens. If no engineer is there, press it to lock them.

> [!TIP] Before you start work
> Check that Server, I/O and the cameras in the header are all **green**. If one is red or grey, see [Troubleshooting](#trouble).

Camera states:

| Shown | Colour | Meaning |
|---|---|---|
| Running | green | The camera takes pictures normally |
| Opening | yellow | The camera is being opened. Wait a moment |
| Error | red | The camera has a problem |
| Stopped | grey | The camera is stopped |
| Camera not supported | red | This camera model cannot be used (call an engineer) |

### Menu

![The "Production" menu](img/w-menu.jpg "small")

Workers use the five "Production" screens. They are listed in the order of the work:

1. **Dashboard**: today's production numbers on one screen
2. **Daily check**: every day before production, check the measurement with the 100 mm gauge
3. **Select part**: choose the part to inspect
4. **Inspection**: inspect parts (the screen you use most)
5. **Results**: look at earlier inspections

## Daily check {#daily-check}

Every day before production, measure the **100 mm gauge** at three places to make sure the cameras measure correctly. When a camera moves a little, or the seam between the cameras shifts, the gauge no longer measures 100 mm.

The three places:

| No. | Place |
|---|---|
| 1 | Centre of the left camera |
| 2 | Boundary between the cameras (where the two images meet) |
| 3 | Centre of the right camera |

The gauge passes when it measures **100 mm ± tolerance** (normally ±1.0 mm).

![The daily check screen](img/w-daily.jpg)

1. **Employee no.**: required. The daily check has no PPMS field (daily check results never record a PPMS).
2. **Progress**: the result of each position 1, 2, 3 (the OK value, NG or Not yet). Click one to choose the position to measure.
3. **Crop image**: the cameras' current image. Frames 1, 2, 3 are where the gauge goes. Each frame has a **Measure** button under it.
4. **Zoom (live)**: a close-up of the current position. The yellow ruler shows 100 mm; the green box at its right end is where the gauge's right end must be.
5. **Result**: the measured length, OK / NG and the result image.

### Steps

1. Enter your employee number if the field is empty.
2. The screen marks the first position that is not OK yet today (normally 1) with a **blue frame**.
3. Place the gauge inside the blue frame, with its right end inside the green box.
4. Press the **Measure** button under the frame (or the PLC inspect button).
5. Read the result.
   - **OK**: the length is shown in green (e.g. 100.05 mm). The screen moves on to the next position by itself.
   - **NG**: shown in red. See "When it is NG" below.
6. Measure positions 2 and 3 the same way.
7. When all three are OK, a green card shows "**Today's daily check done**". Press **Go to inspection** to open the inspection screen.

Frame colours:

| Colour | Meaning |
|---|---|
| Blue | The position to measure now |
| Green | OK today |
| Red | NG today |
| Yellow (dashed) | Not measured yet |

> [!NOTE] How the daily check works
> - A daily-check measurement is recorded like a normal inspection (it needs the employee number), but it is never counted as production.
> - You may measure a position again as often as you like. The last result of the day counts.
> - On a station where "Daily check before inspecting" is on, the inspection and part selection screens show a red "Do the daily check first" when it was not done, was NG, or is older than 24 hours (the set time), and inspection stops. Press **Go to the daily check**, measure, and go back to inspecting when all are OK. When it runs out, **the employee number is cleared too**: the next person to work enters their own number again.
> - While the daily check screen is open, the inspect button measures the gauge too. When you leave the screen, the previous part is selected again.

### When it is NG {#daily-ng}

In the picture above, no gauge was placed at position 1, so it is NG with "**Gauge not found**". Do this for each reason:

| NG reason | Cause | What to do |
|---|---|---|
| Gauge not found | No gauge was found | Check that the whole gauge is inside the frame, and measure again |
| Gauge found more than once | Two or more gauges were found | Check that nothing else (hand, tool, part) is in the frame |
| Gauge length out of tolerance | The length is outside the tolerance | Place the gauge again and measure again |
| Gauge outline not found | The edge of the gauge was not found | Place the gauge again and measure again |

> [!WARNING] If it stays NG
> If it stays NG with the gauge placed correctly, a camera may have moved or the calibration may be wrong. Do not start production: call an engineer. If the crop or a frame is in the wrong place, only somebody who knows the engineering password can correct it.

> [!NOTE]
> Where "Daily check before inspecting" is off, inspection is possible without the daily check, but the dashboard shows "Daily check not done" in red. Do it every day.

## Select part {#select-part}

Choose the part to inspect. Pressing a card selects the part and opens the inspection screen.

![The select part screen](img/w-parts.jpg)

1. **Selected part**: the green bar at the top names the part chosen now. **Show it** moves to its card, **To inspection** goes back to the inspection screen.
2. **Selected card**: the card of the part chosen now is green, with a thick green frame and a "Selected (being inspected)" band. The screen moves to this card when it opens.
3. **Side (LH / RH)**: left parts are **LH left** (cyan), right parts are **RH right** (orange). A part with both sides shows LH and RH side by side in one box.

### Steps

1. Find the part under its "customer / vehicle" heading (e.g. MMC / 5A45).
2. Check that the **part number** and the **side (LH / RH)** match the part you will inspect.
3. Press the card. The inspection screen opens.

What a card shows:

- **Part number** (large) and **part name**
- **LH left / RH right**: the side. The line on the left of the card has the same colour.
- **Grey badge** (e.g. 090P): the variant of the part.
- **AI model not ready** (orange): the AI models of this part are not ready. You can select it, but it will not be inspected correctly. Call an engineer.
- **Cameras not ready** (red): a camera this part needs cannot be used. It is not inspected. Call an engineer.
- **Recipe error** (red text, the card is faded): the part has a setting error and cannot be selected. Call an engineer.

> [!IMPORTANT] LH and RH are different parts
> LH and RH are counted separately. Always check the colour and the text of the side badge so you do not mix up the sides.

> [!NOTE] Inspection layouts
> The cards under "Inspection layouts" inspect several parts with one press. A faded card ("Cannot be used as it is. …") cannot be selected: call an engineer.

> [!NOTE]
> Cards cannot be selected during an inspection. Wait until it has finished.

## Inspection {#inspection}

The screen for inspecting parts. You spend most of the working time on it.

![The inspection screen](img/w-inspection.jpg)

1. **Part**: the part number, vehicle, name and side (LH / RH) being inspected. Always check that it matches the part.
2. **Change part**: opens the select part screen. The part cannot be changed during an inspection. On some stations the machine (PLC) changes the part.
3. **Image**: "Result" shows the result image, "Live (part area)" shows the cameras now.
4. **Pitch table**: the spec, tolerance and measured value of each pitch (distance between clips).
5. **Verdict**: OK / NG / RECHECK in large letters, with the reason. The **Inspect** button below also starts an inspection.
6. **Current count**: the OK and NG counts of the current lot.
7. **Employee no. / PPMS**: the inspector's employee number (required) and the PPMS (optional). The PPMS is the production management (lot) number, not a number of a person.

> [!NOTE] The "Camera adjust", "Edit recipe" and "Edit layout" buttons
> "Camera adjust" (fixes an offset at the seam between cameras), "Edit recipe", and "Edit layout" of an inspection layout are for engineers. Do not press them. On a locked station they are not shown.

> [!NOTE] The "Export images" button
> Saves the images kept from the inspections as one .zip. At first only today's raw images of OK and NG are chosen. Use it only when asked. Inspections and records do not change. On a narrow screen the button is only an icon.

![Export images](img/w-export.jpg "small")

### How to inspect

1. Check that the **part number and side** at the top match the part.
2. Check that the **employee number** is filled in.
3. Place the part on the jig.
4. Press the **PLC inspect button** (or the **Inspect** button on the screen).
5. Wait until "Inspecting…" disappears. Do not move the part.
6. Read the verdict.
   - **OK** (green): good part. Go on with the next part.
   - **NG** (red): bad part. Put it aside. The reason is shown under the verdict. Red cells in the pitch table are the pitches out of tolerance.
   - **RECHECK** (orange): the AI was not sure. Place the part again and inspect it again.
7. When a bundle or pack prompt appears, do the work, then press **OK** (see "Bundle and pack prompts" below).

> [!TIP] How long the result stays
> After an inspection, the image shows the "Result" for a few seconds, then goes back to "Live" by itself. The verdict and the pitch values stay until the next inspection. You can switch "Result / Live" by hand at any time.

> [!NOTE] Inspection timer (only on parts where it is switched on)
> The bar and the number above the image are the time left for one part. They start again with every result. After 0 they turn **red** and show the time over, e.g. "−3.2 s". The timer pauses during the inspection and until you press **OK** on a bundle or pack prompt. You can still inspect when the time is over, and the verdict does not change.

> [!NOTE] When a question appears at the bottom left (only on PCs where an engineer switched it on)
> An AI agent may ask something like "Change the part to …. Is that right?". Press **Yes** only when it is correct. If you are not sure, press **No** or just wait (it disappears after 20 seconds and nothing changes).

### Several parts with one press {#inspection-layout}

When you choose an **inspection layout** on the Select part screen, several parts are inspected with one press.

![Inspecting several parts](img/w-inspection-layout.jpg)

- **P1, P2 …** are the places where the parts lie. Each place has its own verdict: green frame = OK, red frame = NG, orange frame = RECHECK. Take out only the parts at the NG places. Place a RECHECK part again and inspect again.
- The large verdict is for all of them together. One NG part makes it NG.
- **Empty** means that no part lies at a place that may stay empty. It is not counted. A part missing at any other place is NG.
- Every part is counted by itself. With different part numbers, each has its own count, PPMS and **Correct** button (fix or reset the count).
- Press the image of a place (in "Result") to enlarge it.

### Verdicts

| Verdict | Colour | Meaning | What to do |
|---|---|---|---|
| OK | green | Good part | Next part |
| NG | red | Bad part | Put the part aside; read the reason |
| RECHECK | orange | The AI could not decide | Place the part again and inspect again |

- **RECHECK** is not an NG: it is counted neither as NG nor as OK, but on its own (some screens call it "Recheck").
- In the result image, things the AI was not sure about have orange dashed frames.

### Main NG reasons {#ng-reasons}

| Shown | Meaning |
|---|---|
| Part not found | The part, or an end of it, was not found (check how it is placed) |
| No clips detected | Not a single clip was found |
| Wrong number of clips | The number of clips is wrong |
| Wrong clip colour / order | A clip has the wrong colour, type or order |
| Wrong marking colour | The marking has the wrong colour |
| Air hole facing the wrong way | The air hole faces the wrong way |
| Clip pitch out of tolerance | A distance between clips is out of tolerance |
| Clip half inserted | A clip is not pushed in fully |
| Katabu marking not found | The katabu marking was not found |
| Katabu clip flipped | The katabu clip faces the wrong way |
| Inspection step failed | The software had a problem (call an engineer if it repeats) |

### The pitch table

- **Spec (mm)**: the drawing value.
- **Tolerance (±mm)**: the allowed difference.
- **Measured (mm)**: the value measured now. Green inside the tolerance, a **red cell** outside it. "—" before the first inspection.

### Counters, employee number and PPMS

![Counters and employee number](img/w-inspection-bottom.jpg)

1. **Inspect** button: the same as the PLC inspect button.
2. **+1 / +10 / −1 / −10**: correct the current count by hand. Only use them to fix a counting mistake.
3. **Reset count**: sets the current count to 0 (when you start a new lot or box).
4. **Employee no. / PPMS**: saved when you press Enter or click elsewhere.

- **Current count** is the count of the current lot. It stays, even over a day change or a restart of AIKENSA, until you reset it.
- **Today** at the top right is today's total.
- Counts changed by hand are recorded as manual changes, never as inspections.
- The employee number is shared by the inspection and daily check screens; PPMS is used on the inspection screen only. Both stay after a restart.

### Reset the current count

![The reset dialog](img/w-reset.jpg "small")

1. Press **Reset count**.
2. When "Reset the current count to 0? (Today's count is kept.)" appears, press **Reset count**.

### When the employee number is empty

![Employee number not entered](img/w-no-inspector.jpg)

If you press the inspect button while the employee number is empty, nothing is inspected and a yellow notice (1) appears. The employee number field (2) gets a red frame. Enter your employee number and press the inspect button again.

### When the inspect button is refused

When a press is refused, the reason is shown at the top of the screen. The press is not remembered: fix the cause and press again.

| Shown | What to do |
|---|---|
| Inspection running. Press again when it has finished. | Wait for the previous inspection |
| Select a part first | Choose a part on Select part |
| Employee no. is not entered. … | Enter the employee number |
| Do the daily check first. … | Do the daily check |
| The PLC does not allow an inspection now, … | The machine (PLC) holds inspections back. Check the machine and the I/O in the header. Call an engineer if it stays |
| The part the PLC asked for could not be selected. … | Choose the part again on Select part |
| This inspection layout cannot be used. … / This part is a draft. … | Choose another part, or call an engineer |
| Could not inspect: … (red) | A camera or similar problem. Nothing is recorded and the counts do not change. Call an engineer if it repeats |

### Bundle and pack prompts

After a set number of OK parts, a prompt appears in the middle of the screen with a sound.

- **Bundle** (blue): "n parts: bundle them." → bundle the parts.
- **Pack** (red): "n parts: put them in the box." → put the parts in the box.

Press **OK** when the work is done. Prompts only count OK parts. For some parts the current count goes back to 0 by itself after packing.

## Results {#results}

The inspections stored on this PC, newest first. The list refreshes every 10 seconds.

![The results screen](img/w-results.jpg)

1. **Filters**: period (From, To, Today, Yesterday, 7 days, All), part, verdict (All / OK / NG / Recheck) and search (part number, inspector, PPMS).
2. **Download CSV**: saves a CSV file of the current filter, which opens in Excel.
3. **List**: time, part, verdict, reason, inspector, PPMS, pitches and AI time. NG pitches are red and bold. An inspection layout gives one row per part, with its place (P1, P2 …) beside the part.

- **Show more** at the bottom shows 100 older results at a time.
- The "NG" number above the list includes RECHECK results.

### Result details

Press a row to open its details.

![Result details](img/w-results-detail.jpg)

- Verdict, reason, time, inspector and PPMS
- **Result image**
- **Open the raw image (nama)**: the camera image before judging
- **Pitch table**: position, spec and measured value (OK green, NG red)

> [!NOTE] When an image is missing
> Images are deleted automatically after a set number of days (normally 30). Then "Image deleted" is shown. The results themselves (verdicts and measurements) are never deleted.

## Dashboard {#dashboard}

Today's production numbers on one screen. It only shows information: nothing changes when you use it.

![The dashboard](img/w-dashboard.jpg)

1. **Part being inspected**: the current part, its state (Running / Stopped), the time since the last inspection, inspector / PPMS, and the lot's OK, NG and RECHECK counts.
2. **Inspections**: today's total, split into OK / NG / RECHECK.
3. **Defect rate**: NG ÷ inspections (%). RECHECK is not counted as NG. The day before is shown too.
4. **Output**: inspections per hour (pcs/h) and the count of the last hour. Left of it is the **Running time**, right of it the **Cycle time** (time per part).
5. **Inspections per hour**: bars of OK (green), NG (red) and RECHECK (orange) per hour. An hour without a bar was a stop.
6. **NG reasons**: the most frequent NG reasons today, with their counts.

- **<** and **>** at the top right show earlier days. **Today** goes back to today.
- **Running time** leaves out every gap of 10 minutes or more (a setting) between two inspections: such a gap counts as stopped.

![The lower part of the dashboard](img/w-dashboard-health.jpg)

1. **By part**: OK, NG, RECHECK, yield, running time, output, cycle time and time span per part.
2. **Recent events**: what the software did (start, cameras, results, updates of the AI models …).

The bottom line shows the health of the PC:

| Shown | Meaning |
|---|---|
| Daily check done / Daily check not done | Whether today's daily check was done ("not done" is red) |
| Cameras 2/2 running | How many cameras run |
| PLC connected / PLC not connected | The link to the inspect button (PLC) |
| MySQL unsent n | Results not sent to the central server yet |
| n pcs to the next pack | Parts until the next pack prompt |

## The assistant Ai-chan {#assistant}

**Ai-chan** (あい-ちゃん) is a girl with one big eye. She floats on the screen of PCs where an engineer switched her on. An AI answers the questions you type.

![The chat window: ① type your question ② send ③ think longer](img/w-assistant.jpg "small")

1. Press Ai-chan, or **Ask Ai-chan** at the bottom of the left menu. The chat opens in a window. Drag its top to move it, and its bottom right corner to change its size.
2. Type your question and press **Enter** (or **Send**). It answers in the language of the screen: Japanese, English or Indonesian.
3. "Looked up" under an answer means that it searched the records of this PC. Sometimes a button that opens a page appears.

You can ask: how to do the daily check or an inspection, what a word means, how many parts were inspected today, why a part was NG, what to do about a problem. A question may continue the one before ("And yesterday?"), and small talk is fine too.

- Ai-chan looks for free places and moves around. If she is in the way, drag her, or stop her with the pin button in the chat window. During an inspection she closes her eye and does not move.
- When AIKENSA starts, Ai-chan sleeps on the left, wakes up and then flies around. Now and then she changes her clothes, dances or waves. On days like New Year or Christmas she wears that day's outfit. When nobody touches the PC for a while she flies back to the left and sleeps; moving the mouse wakes her.
- **Give an order** (only on PCs where an engineer allowed it): "Start the inspection", "Change the part to …", "Start the daily check", "Set the employee number to …". A **Yes / No** question appears. Check it; it is done only when you press **Yes**, and cancelled after 20 seconds. On other PCs she only explains which button to press.
- **Talk** (only on PCs where an engineer added the voice): press the microphone beside Ai-chan, or beside **Ask Ai-chan**; it turns green. **Call her "Ai-chan" first**, then speak ("Ai-chan, how many parts did we inspect today?"). If you only call her name, she answers "Yes, what can I do for you?" and waits for your question. You can also say "Yes" or "No" to the question of an order. Press the microphone again to stop. She does not answer talk without her name, and it is not stored. (Japanese voices: VOICEVOX:春日部つむぎ / VOICEVOX:ずんだもん)
- **Answers read aloud** (only on PCs with the voice): typed questions are answered through the speaker too. No microphone is needed. The speaker button at the top of the window switches this off. She speaks the language of the screen.
- **Think longer** makes the answer a few seconds slower, but better for difficult questions.
- When an inspection starts, the assistant stops, even in the middle of an answer, and goes on after the inspection.
- For questions about adding parts, tolerances, cameras or calibration it tells you to call an engineer.

![An order: check it, then press ① Yes](img/w-assistant-order.jpg "small")

![Talking: ① the microphone (green = she listens). Question and answer appear beside her](img/w-assistant-talk.jpg "small")

> [!IMPORTANT] The AI can be wrong
> The OK / NG / RECHECK on the inspection screen is always the right verdict. If an answer looks wrong, ask an engineer.

## Troubleshooting {#trouble}

### A red "Camera problem — inspection is not possible" appears

When a camera has a problem, a red notice appears at the top of every screen. It says what kind of problem it is and what to do, step by step.

- **Disconnected**: it usually reconnects by itself. Wait a few seconds. If not, unplug the camera's USB cable, plug it in again and wait about 10 seconds.
- **Not found / no camera detected**: check the USB cable (blue USB3 port) and the light on the camera, and plug it in again.
- The notice disappears by itself when the problem is fixed. No inspection is possible until the camera is back.
- If it does not go away, tell an engineer what the notice says (including the small line at the bottom).

### "I/O: Disconnected" in the header / the inspect button does nothing

- Try the **Inspect** button on the screen.
- Check the power and the LAN cable of the PLC. AIKENSA reconnects by itself (at least every 30 seconds).
- If it does not come back, call an engineer.

### "Server: Disconnected" in the header

- AIKENSA itself may have stopped. Check that the black window was not closed.
- Double-click the AIKENSA icon on the Desktop again.
- If it does not come back, call an engineer.

### "This screen hit an error"

Press **Reload**. If it keeps happening, take a photo of the text and send it to an engineer.

### Orange "This PC has no parts" or "Give this PC a station name"

An engineer has to do this. Call an engineer.

### NG keeps coming {#ng-repeats}

- Check how the part is placed (correctly and fully on the jig).
- Check that the part number and the side (LH / RH) match the part.
- Check that nothing (hand, tool) is on the jig or in front of the cameras.
- If the same NG keeps coming, call an engineer.
