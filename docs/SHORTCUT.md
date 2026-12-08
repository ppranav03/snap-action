# iPhone Shortcut setup

You build two shortcuts:

| Shortcut | What it does |
|---|---|
| **Snap Action** | Sends the image to your laptop |
| **Snap Handle** | Shows each proposal, asks you to confirm, and answers questions |

They are separate so that **Snap Handle** can run itself again after you answer
a question. Build **Snap Handle** first.

Button and field names can differ slightly between iOS versions. To add an
action, search its name in the action search bar.

## Before you start

1. On the laptop, run `ipconfig` and note the **IPv4 Address** of your Wi-Fi
   adapter, for example `192.168.1.20`.
2. Start the server:
   `uv run uvicorn main:app --host 0.0.0.0 --port 8000`
3. On the iPhone, on the same Wi-Fi, open `http://192.168.4.60:8000/health` in
   Safari. You should see `{"ok":true}`.
4. Have your `API_TOKEN` from `.env` ready, **without quotation marks**.
5. Make sure the Mail app has an account set up.

Below, replace `LAPTOP_IP` with your address.

## Two techniques used below

- **Naming a value:** after an action that produces a value, add
  **Set Variable** and type the name shown. It reads "Set variable *name* to
  *previous result*".
- **Inserting a value:** tap a field, then pick the variable from the bar above
  the keyboard (or tap **Select Variable**).

## Shortcut 1: Snap Handle

Create a new shortcut and name it exactly `Snap Handle`.

### A. Read the response

1. **Get Dictionary from Input**. Set its input to **Shortcut Input**.
2. **Set Variable**: `Response`.
3. **Get Dictionary Value**: Get **Value** for `actions` in `Response`.
4. **Set Variable**: `Actions`.

### B. Show errors

5. **If**: input `Actions`, condition **does not have any value**.
6. Inside the If: **Get Dictionary Value**, `detail` in `Response`.
7. Inside the If: **Show Alert**. Message: the result of step 6. Turn
   **Show Cancel Button** off.
8. Inside the If: **Stop This Shortcut**.
9. Leave **Otherwise** empty (or remove it). Continue below **End If**.
10. **Get Dictionary Value**: `notice` in `Response`.
11. **Set Variable**: `Notice`.
12. **If**: `Notice` **has any value**. Inside it, **Show Alert** with message
    `Notice`, Cancel button off.

### C. Go through each proposal

13. **Repeat with Each**: input `Actions`. **Every step until "End Repeat" goes
    inside this block.**
14. **Get Dictionary Value**: `type` in **Repeat Item**.
15. **Set Variable**: `Type`.
16. **Get Dictionary Value**: `display` in **Repeat Item**.
17. **Set Variable**: `Display`.

### D. Calendar event

18. **If**: `Type` **is** `calendar_event`.
19. Inside it: **Choose from Menu**. Prompt: insert `Display`. Options:
    `Add to Calendar` and `Skip`.

Put steps 20 to 30 under the **Add to Calendar** branch. Leave **Skip** empty.

20. **Get Dictionary Value**: `title` in **Repeat Item**.
21. **Set Variable**: `Title`.
22. **Get Dictionary Value**: `start` in **Repeat Item**.
23. **Get Dates from Input** (input: the result of step 22).
24. **Set Variable**: `Start`.
25. **Get Dictionary Value**: `end` in **Repeat Item**.
26. **Get Dates from Input** (input: the result of step 25).
27. **Set Variable**: `End`.
28. **Get Dictionary Value**: `location` in **Repeat Item**, then
    **Set Variable**: `Location`.
29. **Get Dictionary Value**: `notes` in **Repeat Item**, then
    **Set Variable**: `Notes`.
30. **Add New Event**. Set the title to `Title`, start to `Start` and end to
    `End`. Expand the action and set **Location** to `Location`, **Notes** to
    `Notes`, and pick your **Calendar**.

### E. Email draft

31. Below the previous **End If**, add **If**: `Type` **is** `email_draft`.
32. Inside it: **Choose from Menu**. Prompt: `Display`. Options: `Write Email`
    and `Skip`.

Put steps 33 to 36 under **Write Email**.

33. **Get Dictionary Value**: `to` in **Repeat Item**, then
    **Set Variable**: `To`.
34. **Get Dictionary Value**: `subject` in **Repeat Item**, then
    **Set Variable**: `Subject`.
35. **Get Dictionary Value**: `body` in **Repeat Item**, then
    **Set Variable**: `Body`.
36. **Send Email**. Recipients: `To`. Subject: `Subject`. Message: `Body`.
    Expand the action and make sure **Show Compose Sheet is ON**. This is what
    stops the email from sending by itself.

### F. Question

37. Below the previous **End If**, add **If**: `Type` **is** `clarification`.
38. Inside it: **Get Dictionary Value**: `clarification_id` in **Repeat Item**,
    then **Set Variable**: `QuestionID`.
39. **Ask for Input**: type **Text**, prompt `Display`.
40. **Set Variable**: `Answer`.
41. **URL**: `http://LAPTOP_IP:8000/clarify`
42. **Get Contents of URL**, expanded:
    - Method: **POST**
    - Headers: add `X-Auth-Token` with your token
    - Request Body: **JSON**
    - Add a **Text** field: key `clarification_id`, value `QuestionID`
    - Add a **Text** field: key `answer`, value `Answer`
43. **Run Shortcut**: choose **Snap Handle** (this shortcut). Set its input to
    **Contents of URL**.

### G. Nothing to do

44. Below the previous **End If**, add **If**: `Type` **is** `no_action`.
45. Inside it: **Show Alert** with message `Display`, Cancel button off.

The last **End If** is followed by **End Repeat**.

### Outline to compare against

```
Get Dictionary from Shortcut Input          -> Response
Get "actions"                               -> Actions
If Actions has no value
    Show "detail", Stop
End If
If Notice has value: Show Alert
Repeat with each item in Actions
    Get "type" -> Type,  "display" -> Display
    If Type is calendar_event
        Menu: Add to Calendar -> ... Add New Event
              Skip
    End If
    If Type is email_draft
        Menu: Write Email -> ... Send Email (compose sheet ON)
              Skip
    End If
    If Type is clarification
        Ask for Input, POST /clarify, Run Shortcut "Snap Handle"
    End If
    If Type is no_action
        Show Alert
    End If
End Repeat
```

## Shortcut 2: Snap Action

Edit your existing upload shortcut, or create one named `Snap Action`.

1. Open the shortcut's details (**ⓘ**) and turn on **Show in Share Sheet**. Set
   it to receive **Images**. For "if there's no input", choose
   **Ask For Photos**.
2. **URL**: `http://LAPTOP_IP:8000/analyze`
3. **Get Contents of URL**, expanded:
   - Method: **POST**
   - Headers: add `X-Auth-Token` with your token
   - Request Body: **Form**
   - Add a field of type **File**: key `file`, value **Shortcut Input**
4. **Run Shortcut**: **Snap Handle**, with input **Contents of URL**.

If your existing shortcut already picks the image another way, keep that and use
its output as the form's file value.

## First run

Open a flyer in Photos, tap **Share**, then **Snap Action**. iOS asks for
permission to use the local network, Calendar and Mail. Allow these.

## Test checklist

| Test | Expected |
|---|---|
| Flyer with date and time | Menu appears; **Skip** creates nothing |
| Choose **Add to Calendar** | Event has the same date and time as the menu showed |
| Flyer with an email address | Compose sheet opens; nothing sends until you tap Send |
| Flyer with no start time | Question appears; your answer produces a new menu |
| Wrong token | Alert saying the token is missing or invalid |

## Troubleshooting

| Problem | Check |
|---|---|
| Could not connect | Server running with `--host 0.0.0.0`, same Wi-Fi, correct IP (it can change) |
| "Missing or invalid X-Auth-Token" | Header name spelled exactly; no quotes or spaces in the value |
| Nothing happens | `Type` comparisons spelled exactly, with underscores |
| Wrong or empty event date | Add **Show Result** after step 24 to see what was parsed |
| "That question expired" | Questions last 15 minutes and are lost if the server restarts |
| Request times out | Share the image again; a slow model plus the backup can exceed the phone's wait |
