# AIKENSA user manual — for workers

## Introduction {#intro}

AIKENSA (AI inspection) checks the 5 AGC window seals on a tray with a camera and AI. The part, the lot, the serial and the inspection instructions come from the PLC (the machine) by themselves. The results go back to the PLC by themselves too.

This manual is for the workers at the AGC inspection machine. This machine has no daily check. A normal day goes like this:

1. Start AIKENSA ([Start and quit](#start))
2. Check that everything at the top of the screen is green ([The screen](#screen))
3. Enter your **Employee no.** ([Inspection](#inspection))
4. Run the machine. The PLC starts the inspection of each tray by itself
5. When a position is **NG**, read the reason and check the part ([NG reasons](#ng-reasons))
6. Quit AIKENSA at the end of the work

> [!IMPORTANT] Do not use the Engineering menu
> The "Engineering" part of the left menu (Setup, Parts & recipes, Settings and so on) is for engineers. Workers only use the four "Production" screens. On a locked machine the menu only shows "Engineering mode", which needs a password. Inspection works as usual while it is locked.

## Start and quit {#start}

### Start

1. Switch the PC on.
2. Double-click the **AIKENSA** icon on the Desktop (not needed on a PC where AIKENSA starts by itself).
3. A small, minimised black window (the server) and the full-screen AIKENSA window open.

> [!WARNING] Do not close the black window
> The minimised black window is AIKENSA itself. Closing it stops AIKENSA, and the PLC gets no more results.

- The employee number entered last time is still there. When another person takes over, enter the new number.
- Right after the start, or right after the part changes, only the first inspection can take about 20 seconds, because the AI models are getting ready. After that, one inspection normally takes less than one second.

### Quit

![The quit dialog](img/w-quit.jpg "small")

1. Check that the inspection of the tray has finished (you cannot quit during an inspection).
2. Press the red **Quit** button at the top right.
3. When "Quit AIKENSA?" appears, press **Quit**. "AIKENSA has stopped" appears and the window closes.

- Counts and results are saved: they are not lost when you quit.
- While AIKENSA is not running, the PLC gets no results. Stop the machine first, then quit.
- On machines where this is switched on in the settings, the PC switches off by itself when the PLC tells it to (normally this is off).

## The screen {#screen}

![The AIKENSA screen](img/w-screen.jpg)

The screen has three parts:

1. **Header** (top): date and time, connection states, the manual, the language switch and the Quit button
2. **Menu** (left): switches between screens
3. **Work area** (right): the screen you chose

### Header

![Header](img/w-header.jpg)

1. **Inspection Software**: move the mouse over it to see this PC's station name.
2. **Date and time**: from this PC's clock.
3. **Server**: the link to AIKENSA itself. "Connected" (green) is normal.
4. **PLC**: the link to the PLC (the machine). "Connected" (green) is normal.
5. **cam1 / cam2**: the cameras. cam1 inspects the tray; cam2 only shows the tape. "Running" (green) is normal.
6. **Manual**: opens this manual, at the part about the screen you are on.
7. **日本語 / EN / ID**: switches the language of the screen (Japanese, English, Indonesian).
8. **Quit**: quits AIKENSA.

> [!TIP] Before you start work
> Check that Server, PLC, cam1 and cam2 are all **green**. A yellow "Opening" (camera) or "Connecting" (Server) means that the link is being made: wait a moment. If one is red or grey, see [Troubleshooting](#trouble).

### Menu

![The "Production" menu](img/w-menu.jpg "small")

Workers use the four "Production" screens. From top to bottom:

1. **Dashboard**: today's production numbers on one screen
2. **Select part**: shows the part the PLC chose
3. **Inspection**: shows the inspection of the trays (the screen you use most)
4. **Results**: look at earlier inspections

## Inspection {#inspection}

Keep this screen open while you work. The PLC starts the inspections by itself.

![The inspection screen](img/w-inspection.jpg)

1. **Part / Lot / Serial**: the tray now, as the PLC sent it. **PLC instruction** on the right is what the PLC is asking for now.
2. **Link to the PLC**: **connected** (green) is normal. For **waiting** and **server stopped** (red), see [Troubleshooting](#trouble).
3. **Tray**: the picture and the result of the 5 positions. Before an inspection it shows **Live (current picture)**, after it the pictures of the result.
4. **Counts**: the OK / NG counts of the **Lot** and of **Today**, the number **Per hour** and the **Today total**.
5. **Correct the counts**: buttons to correct the numbers by hand.
6. **Employee no.**: the number of the person working.
7. **Inspect / Tape check**: buttons to inspect from the screen. Normally you do not use them.
8. **Tape camera**: a picture to watch the tape. It is not used for the inspection.

### What happens with one tray

1. The part, the lot and the serial come from the PLC and appear in the top row. Check that the part matches the parts on the tray.
2. **Set check**: checks the position of the ends of the parts placed on the tray.
3. **Tape check**: checks the position of the ends of the tape on the parts. This result is counted.
4. When needed, the PLC asks for a **re-inspection**. It is exactly the same check as the tape check. Normally it is not counted.
5. The result goes to the PLC after every inspection. When the PLC instruction goes back to **idle (0)**, the screen goes back to live. You can see earlier results on [Results](#results).

- During an inspection a blue **Inspecting** appears in the top row. Do not move the parts or the tray.
- For trays with the lot "IV4" (the screen shows 10 digits after it), when this is switched on for the part, the PLC gets the tape result of the IV4 sensor as it is. AIKENSA then does no tape check and counts nothing. The screen shows a blue note and the sensor's result for each position (no pictures).

### Reading the result of each position

![Result of the tape check (position 3 is NG, position 5 has no part)](img/w-tray.jpg)

| Shown | Colour | Meaning | What to do |
|---|---|---|---|
| none | orange | No part at this position. Counted neither as OK nor as NG | If there is a part but it says "none", check how it is placed |
| Set OK / Tape OK | green | The ends are inside the allowed range | Nothing |
| Set NG / Tape NG | red | An end is out of position, or was not found | Read the [NG reasons](#ng-reasons) and check the part at this position |
| — | grey | Not inspected yet | Wait |

The small text under the result is the result of the left end (**L**) and the right end (**R**). Example: "L OK -33.1 · R —"

- **OK** / **NG** and a number: the number is the offset in the picture (px), not mm. It does not have to be 0: inside the allowed range it is OK.
- **miss**: the end was not found (the position is NG).
- **—**: this end is not checked (the part's settings decide this).

In the result picture, a green frame is an OK end and a red frame is an NG end. A thin grey frame with "OFF" is an end that is not checked. The **Tray markers** under the positions are pictures of the marks at the left and right of the tray. Normally they are only shown and not used for the verdict.

### NG reasons {#ng-reasons}

"NG reasons" on the [Dashboard](#dashboard) uses these words. On the inspection screen the small text tells you the reason.

| NG reason | Small text on the inspection screen | Cause | What to do |
|---|---|---|---|
| Left end out of position | L NG and a number | The part or the tape at the left end is outside the allowed range | Check the position of the part and the tape at the left end |
| Left end not found | L miss | The AI cannot find the left end | Check that the left end is not covered and that the tape is on it |
| Right end out of position | R NG and a number | The part or the tape at the right end is outside the allowed range | Check the position of the part and the tape at the right end |
| Right end not found | R miss | The AI cannot find the right end | Check that the right end is not covered and that the tape is on it |
| Centre NG | Neither L nor R is NG or miss | A defect between the two ends (only parts whose centre is checked too) | Check the place with the red frame in the picture |

- The dashboard only shows the NG of inspections that are counted. Set NG does not appear there. When one position has more than one reason, only the first is counted, in the order left end, right end, centre.
- If the same NG keeps coming, see [NG keeps coming](#ng-repeats).

### Counts and employee number

- **Lot**: the OK / NG counts of the lot now. **Today**: today's counts of the part now. One part counts as 1.
- **Today total**: today's OK and NG of all parts together. **Per hour**: today's number per hour, all parts together (long breaks are left out).
- Only the OK and NG of the tape check are counted. The set check and "none" are not. When a tray with the same lot and serial gets another tape check, the new result replaces the old counts. Nothing is counted twice.
- **Correct the counts** (-10 / -1 / +1 / +10): corrects the numbers of **Lot** and **Today**. Only use it to fix a counting mistake. **Today total**, **Per hour** and the inspection results do not change.
- **Reset the lot counts**: sets the lot counts to 0. Today's counts stay. A question appears first: press **Reset the lot counts** again to set them to 0.
- **Employee no.**: saved when you press **Enter** or click elsewhere. The number is stored with the inspection results and also sent to the central server (MySQL).
- While the employee number is empty, the field has a red frame and a yellow "Employee no. is empty" appears. The PLC inspections still run, but the results have no number. Always enter it before you start work.

### Inspect from the screen

Do this only when an engineer asks you to, or when you want to check something. Make sure that the machine has stopped, then press **Inspect** (set check) or **Tape check**.

- The result is shown on the screen and stored. It is not sent to the PLC.
- A **Tape check** is counted and sent to the central server, for the lot and serial shown at the top of the screen (not while the PLC has not sent a lot and a serial yet). It replaces the earlier result of that serial, so do not try it with another tray.
- When the inspection was not possible, a red "Inspection error (from the screen, nothing sent to the PLC)" appears.
- The buttons do not work while no part has come from the PLC, and during an inspection.

### When a red "Inspection error" appears {#inspection-error}

![Inspection error: no part has the PLC's part number 9](img/w-error.jpg)

When an inspection was not possible, a red "**Inspection error → all NG to the PLC**" appears. AIKENSA answers NG for every position, so that the PLC does not have to wait.

The parts on this tray were not inspected. It does not mean that they are bad. The tray is not counted and not sent to the central server. It stays on the Results screen with the mark "error". The English text in the red box tells you the cause.

| English text | Cause | What to do |
|---|---|---|
| no frame from cam1 | No picture comes from the camera | See the camera problem in [Troubleshooting](#trouble) |
| no AGC part file has PLC part number 9 | No part has the PLC's part number (here: 9). 0 means that the PLC has not sent a part | Check the part setting of the machine. If it is right, call an engineer |
| Anything else (has no class … and so on) | A problem with the AI models or the settings | Take a photo of the English text and call an engineer |

Fix the cause, then inspect the tray again.

## Select part {#select-part}

![The select part screen](img/w-parts.jpg)

The PLC chooses the part by itself. This screen only shows it: pressing a card does not change the part.

- **The box at the top**: the part number the PLC sent, and the part that is chosen.
- **The card with the green frame**: the part now. It has the mark "inspecting".
- **PLC number**: the number the PLC uses to choose this part.

"**Waiting for the PLC's part**" means that the PLC has not sent a part yet, or that no part has the PLC's number. If the part does not match the parts on the tray, stop the machine and check its part setting. Check the side (LH / RH) too.

## Results {#results}

The tray inspections stored on this PC, newest first. The list refreshes every 10 seconds.

![The results screen](img/w-results.jpg)

- **Period**: From and To, or **Today** / **Yesterday** / **7 days** / **All**
- **Part** and **Inspection** (set check / tape check / re-inspection)
- **All / PLC / from the screen**: where the inspection was started from
- **All / OK / NG / none**: NG = at least one NG; OK = at least one OK and no NG; none = neither OK nor NG (trays without any part, and IV4 lots that AIKENSA did not inspect)
- **Search**: lot, serial or employee number
- **Download CSV**: saves a CSV file of the current filter, which opens in Excel.

One row is one inspection. OK / NG / none are the numbers of positions on that tray. **ms** is the time the inspection took (1000 ms = 1 second). **Show more** at the bottom shows 100 older results at a time. OK / NG above the list are the totals of the rows shown. They include set checks and others, so they differ from the counts on the inspection screen.

### Result details

Press a row to open the result and the picture of each position.

![Result details](img/w-results-detail.jpg)

- **Result picture** / **Raw picture** at the top right switches between the pictures with the verdict and the pictures before judging.
- No picture is saved of a position with "none".
- Pictures are deleted automatically after a set number of days (normally 30). The results themselves are not deleted.

## Dashboard {#dashboard}

Today's production numbers on one screen. It only shows information. It counts every part of the tape checks that are counted, one by one.

![The dashboard](img/w-dashboard.jpg)

1. **Part being inspected**: the part now, its state (Running / Stopped) and the time since the last inspection, the employee number, lot / serial, and the lot's OK and NG counts.
2. **Inspections**: today's total, split into OK / NG. Counts corrected by hand are not included. RECHECK is always 0 on this machine.
3. **Defect rate**: NG ÷ inspections (%). The yield and the day before are shown too.
4. **Output**: inspections per hour (pcs/h) and the count of the last hour. Left of it is the **Running time**, right of it the **Cycle time** (time per part). At the start of the work "—" is shown.
5. **Inspections per hour**: bars of OK (green) and NG (red) for each hour.
6. **NG reasons**: today's NG reasons and their counts ([NG reasons](#ng-reasons)).
7. **By part**: OK, NG, yield, running time and so on for each part.
8. **Recent events**: what the software did (inspection results, the link to the PLC and so on).

- **<** and **>** at the top right show earlier days. **Today** goes back to today. On an earlier day, **Part being inspected** and the bottom row are not shown.
- The bottom row shows the link to the PLC, how many cameras run, and **MySQL unsent** (results not sent to the central server yet; only on PCs that use MySQL). A gap of 10 minutes or more (a setting) without an inspection counts as stopped and is left out of the running time.

## Troubleshooting {#trouble}

### "Camera problem — inspection is not possible" / "Tape camera problem" appears

A notice appears at the top of every screen. It says what kind of problem it is and what to do, step by step.

- Red "Camera problem — inspection is not possible": a problem with **cam1**. Trays cannot be inspected. When the PLC asks for an inspection now, it gets NG for every position. Stop the machine.
- Orange "Tape camera problem — trays are still inspected": a problem with **cam2** only. Only the picture of the tape camera is missing; the inspection goes on as usual.
- It usually reconnects by itself. If it does not come back after a few seconds, unplug the camera's USB cable, plug it in again and wait about 10 seconds.
- The notice disappears by itself when the problem is fixed. If it does not go away, tell an engineer what the notice says (including the small English text under the steps).

### The PLC is "waiting" / "server stopped" ("PLC: Disconnected" in the header)

There is no link to the PLC, so no inspection starts.

- **waiting**: AIKENSA is waiting for the PLC. Check the power and the LAN cable of the PLC. When the link is back, it changes to **connected** by itself.
- **server stopped**: AIKENSA cannot listen for the PLC. It tries again by itself every 5 seconds. If it does not come back, call an engineer.

### "Server: Disconnected" in the header

AIKENSA itself may have stopped. Check that the black window was not closed, and double-click the AIKENSA icon on the Desktop again. If it does not come back, call an engineer.

### "This screen hit an error"

Press **Reload**. If it keeps happening, take a photo of the text and send it to an engineer.

Also call an engineer when an orange "Give this PC a station name" or "No AGC part files" appears.

### NG keeps coming {#ng-repeats}

- Check that there is no red "Inspection error". If there is, see [Inspection error](#inspection-error).
- Check that the part and the side (LH / RH) on the screen match the parts on the tray.
- If it is always the same position, check that this position of the tray is not dirty or damaged, and that the part is placed correctly and fully.
- Check that nothing (hand, tool) is on the tray or in front of the camera.
- If the same NG still keeps coming, call an engineer. Also tell them the lot, the serial and the number of the NG position.
