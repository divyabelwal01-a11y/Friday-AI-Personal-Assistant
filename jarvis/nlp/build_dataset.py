
"""Expands hand-written templates into the intents dataset (data/intents.json).
Run:  python -m jarvis.nlp.build_dataset   (then  python train_model.py)"""
import itertools
import random
import re

from .engine import INTENTS_FILE, save_intents

SLOTS = {
    "city": ["Mumbai", "Delhi", "London", "New York", "Tokyo", "Paris", "Berlin", "Sydney", "Dubai", "Jaipur", "Toronto", "Singapore"],
    "topic": ["Albert Einstein", "black holes", "machine learning", "the Eiffel Tower", "photosynthesis", "the Roman Empire",
              "quantum computing", "Marie Curie", "the solar system", "blockchain", "Nikola Tesla", "climate change", "the internet"],
    "query": ["best python tutorials", "cheap flights to goa", "healthy dinner recipes", "latest smartphones", "how to learn guitar",
              "flask documentation", "nearby restaurants", "football scores"],
    "video": ["lofi music", "python tutorial", "cooking pasta", "funny cats", "workout routine", "guitar lessons", "space documentary"],
    "app": ["notepad", "calculator", "chrome", "paint", "file explorer", "vs code", "spotify", "word", "excel", "task manager", "firefox", "edge"],
    "site": ["youtube", "github", "stack overflow", "linkedin", "reddit", "wikipedia", "amazon", "netflix", "google maps", "whatsapp web"],
    "folder": ["downloads", "documents", "desktop", "pictures", "music", "videos"],
    "file": ["resume.pdf", "budget.xlsx", "notes.txt", "report.docx", "photo.jpg", "presentation.pptx"],
    "lang": ["spanish", "french", "german", "hindi", "japanese", "italian", "arabic", "korean", "portuguese", "russian"],
    "phrase": ["good morning", "thank you very much", "where is the station", "how are you", "I love this city", "see you tomorrow"],
    "math": ["12 times 8", "15 percent of 240", "square root of 144", "45 plus 67", "100 divided by 8", "2 to the power of 10", "250 minus 87", "3 * (4 + 5)"],
    "when": ["in 10 minutes", "tomorrow at 9am", "at 6 pm", "in 2 hours", "tonight at 8", "on friday at 5pm", "in 30 minutes"],
    "thing": ["call mom", "buy groceries", "submit the report", "take medicine", "water the plants", "pay the electricity bill", "book train tickets"],
    "alarmtime": ["6:30 am", "7 am", "5:45 pm", "tomorrow at 6 am", "in 45 minutes", "8 pm"],
    "task": ["finish the project report", "buy milk", "clean the desk", "prepare presentation", "renew passport", "call the dentist"],
    "note": ["ideas for the weekend trip", "wifi password is on the router", "meeting agenda for monday", "book list to read"],
    "event": ["team meeting", "dentist appointment", "lunch with Priya", "project review", "yoga class"],
    "fact": ["my favorite color is blue", "my name is Arjun", "I live in Pune", "call me Boss", "my favorite food is biryani", "remember that my locker code is on my desk"],
    "cmd": ["system info", "network status", "disk usage"],
    "lang_code": ["python", "javascript", "java", "c++"],
    "code": ["a fibonacci function", "binary search", "a flask hello world app", "a function to reverse a string", "read a csv file", "sort a list of dictionaries"],
}

T = {
 "greeting": (["hello", "hi", "hey", "hey friday", "hello friday", "good morning", "good afternoon", "good evening", "hi there", "howdy", "yo friday", "greetings", "wake up friday", "are you there friday", "hiya", "morning friday"],
              ["__dynamic__"]),
 "goodbye": (["bye", "goodbye", "see you later", "good night", "talk to you later", "see you tomorrow friday", "i am leaving now", "that is all for now", "catch you later", "bye bye friday", "shut down conversation", "i'm done for today"],
             ["Goodbye, {name}. I'll be here whenever you need me.", "Until next time, {name}.", "Signing off. Have a great day."]),
 "thanks": (["thanks", "thank you", "thanks friday", "thank you so much", "much appreciated", "that was helpful", "great job", "perfect thanks", "cheers", "awesome thank you", "i appreciate it", "nice work"],
            ["You're welcome, {name}.", "Happy to help.", "Anytime. That's what I'm here for."]),
 "how_are_you": (["how are you", "how are you doing", "how's it going", "how do you feel", "are you okay", "what's up", "how have you been", "how is your day", "you doing good friday", "hows life"],
                 ["All systems running smoothly, thank you for asking. How are you?", "Operating at full capacity. What can I do for you?"]),
 "identity": (["who are you", "what is your name", "what are you", "tell me about yourself", "introduce yourself", "are you a robot", "are you human", "what should i call you", "who am i talking to", "are you an AI", "what's your name"],
              ["I'm {bot}, your personal AI assistant. I combine a trained intent classifier with voice control, productivity tools and desktop automation.", "My name is {bot}. I'm an AI assistant built with Python, Flask and machine learning, here to help you get things done."]),
 "creator": (["who made you", "who created you", "who built you", "who developed you", "who is your developer", "which team made this project", "who programmed you", "where do you come from"],
             ["Flask, Scikit-learn and NLTK. More projects at"]),
 "capabilities": (["what can you do", "what are your features", "help me with something", "what are your capabilities", "how can you help me", "show me what you can do", "list your skills", "what do you know how to do", "what tasks can you perform", "what commands do you support"],
                  ["__dynamic__"]),
 "help": (["help", "i need help", "how do i use you", "how does this work", "show me the commands", "give me some examples", "what should i say", "i'm stuck", "usage instructions", "how to talk to you"],
          ["__dynamic__"]),
 "compliment": (["you are awesome", "you're smart", "i love you friday", "you are the best assistant", "you are amazing", "good bot", "you're so helpful", "you are very intelligent", "impressive", "well done friday"],
                ["Thank you, {name}. Your kind words are noted in my logs.", "That's kind of you to say. Back to work?"]),
 "motivate": (["motivate me", "give me some motivation", "i need inspiration", "say something inspiring", "i'm feeling lazy", "cheer me up", "i feel demotivated", "tell me a motivational quote", "inspire me", "encourage me"],
              ["__dynamic__"]),
 "joke": (["tell me a joke", "say something funny", "make me laugh", "do you know any jokes", "joke please", "i want to hear a joke", "crack a joke", "tell me something funny", "got any jokes", "entertain me"], ["__dynamic__"]),
 "time": (["what time is it", "tell me the time", "current time", "what's the time now", "time please", "do you have the time", "what is the time in {city}", "time in {city}", "what's the time in {city} right now", "show me the clock"], ["__dynamic__"]),
 "date": (["what is the date today", "what's today's date", "which day is it today", "tell me the date", "what day is today", "today's date please", "what is today", "current date", "which month is it", "what year is it"], ["__dynamic__"]),
 "weather": (["what's the weather like", "weather in {city}", "how is the weather in {city} today", "is it going to rain in {city}", "temperature in {city}", "will it be sunny tomorrow", "tell me the forecast", "do i need an umbrella today", "how hot is it outside", "weather forecast for {city}", "what's the temperature right now", "is it cold in {city}", "check the weather", "how's the weather"], ["__dynamic__"]),
 "news": (["tell me the news", "latest news", "what's happening in the world", "show me today's headlines", "news about {topic}", "read me the headlines", "any breaking news", "top stories today", "what's in the news", "give me a news update", "news on {topic}", "headlines please"], ["__dynamic__"]),
 "wikipedia": (["who is {topic}", "what is {topic}", "tell me about {topic}", "search wikipedia for {topic}", "wikipedia {topic}", "explain {topic}", "define {topic}", "give me information about {topic}", "look up {topic}", "what do you know about {topic}", "describe {topic}", "who was {topic}"], ["__dynamic__"]),
 "web_search": (["google {query}", "search google for {query}", "search the web for {query}", "look up {query} online", "find {query} on google", "search for {query}", "can you google {query}", "do a web search on {query}", "browse the internet for {query}", "google it"], ["__dynamic__"]),
 "youtube": (["search youtube for {video}", "play {video} on youtube", "open youtube and search {video}", "find {video} videos on youtube", "youtube {video}", "show me {video} on youtube", "watch {video} on youtube", "play some {video}", "i want to watch {video}", "search {video} on youtube"], ["__dynamic__"]),
 "calculate": (["calculate {math}", "what is {math}", "compute {math}", "how much is {math}", "solve {math}", "{math}", "can you calculate {math}", "tell me {math}", "evaluate {math}", "do the math {math}", "what's {math}", "work out {math}"], ["__dynamic__"]),
 "translate": (["translate {phrase} to {lang}", "how do you say {phrase} in {lang}", "translate {phrase} into {lang}", "what is {phrase} in {lang}", "say {phrase} in {lang}", "can you translate {phrase} to {lang}", "i need a translation to {lang}", "translate this sentence to {lang}", "convert {phrase} to {lang}", "{phrase} in {lang}"], ["__dynamic__"]),
 "reminder": (["remind me to {thing} {when}", "set a reminder to {thing} {when}", "remind me {when} to {thing}", "can you remind me to {thing}", "create a reminder for {thing} {when}", "add a reminder {thing}", "don't let me forget to {thing}", "reminder {thing} {when}", "i need a reminder", "please remind me about {thing} {when}"], ["__dynamic__"]),
 "alarm": (["set an alarm for {alarmtime}", "wake me up at {alarmtime}", "alarm for {alarmtime}", "set alarm {alarmtime}", "create an alarm at {alarmtime}", "can you set an alarm", "i need an alarm for {alarmtime}", "ring the alarm at {alarmtime}", "wake me up tomorrow morning", "set a wake up alarm"], ["__dynamic__"]),
 "note_add": (["take a note {note}", "make a note that {note}", "note down {note}", "write this down {note}", "save a note {note}", "add a note {note}", "create a new note", "jot down {note}", "i want to take a note", "note that {note}"], ["__dynamic__"]),
 "note_list": (["show my notes", "list my notes", "what notes do i have", "read my notes", "open my notes", "display all notes", "do i have any notes", "show me my saved notes", "what did i write down", "my notes please"], ["__dynamic__"]),
 "task_add": (["add a task {task}", "add {task} to my to-do list", "create a task to {task}", "new todo {task}", "i need to {task}", "put {task} on my task list", "add task {task} high priority", "add to my todo list {task}", "remember to {task} as a task", "create a to-do {task}"], ["__dynamic__"]),
 "task_list": (["show my tasks", "what's on my to-do list", "list my tasks", "what do i need to do today", "show my todo list", "what are my pending tasks", "display my tasks", "do i have any tasks", "what's pending", "read my to-do list"], ["__dynamic__"]),
 "task_complete": (["complete task {task}", "mark {task} as done", "i finished {task}", "task done {task}", "mark task 1 as complete", "finish task 2", "check off {task}", "i have completed {task}", "complete the first task", "tick off {task}"], ["__dynamic__"]),
 "event_add": (["schedule {event} {when}", "add {event} to my calendar {when}", "create an event {event} {when}", "book {event} {when}", "set up {event} {when}", "put {event} on my calendar", "add a calendar event", "schedule a meeting {when}", "new appointment {event} {when}", "plan {event} {when}"], ["__dynamic__"]),
 "event_list": (["what's on my calendar", "show my schedule", "what meetings do i have today", "do i have any events tomorrow", "list my events", "what's my agenda", "what do i have this week", "show my upcoming events", "check my calendar for today", "am i free tomorrow"], ["__dynamic__"]),
 "open_app": (["open {app}", "launch {app}", "start {app}", "please open {app}", "can you open {app} for me", "run {app}", "bring up {app}", "fire up {app}", "open the {app} application", "i want to use {app}"], ["__dynamic__"]),
 "open_website": (["open {site}", "go to {site}", "take me to {site}", "launch {site} website", "open the {site} website", "browse to {site}", "visit {site}", "open {site} in the browser", "navigate to {site}", "show me {site}"], ["__dynamic__"]),
 "open_folder": (["open my {folder} folder", "open {folder}", "show me my {folder}", "open the {folder} folder", "take me to my {folder}", "browse {folder} folder", "go to {folder} directory", "open my {folder}", "i want to see my {folder}", "launch {folder} folder"], ["__dynamic__"]),
 "open_file": (["open file {file}", "open the file {file}", "find and open {file}", "open {file}", "show me the file {file}", "launch {file}", "i need to open {file}", "can you open my file {file}", "open document {file}", "load the file {file}"], ["__dynamic__"]),
 "open_gmail": (["open gmail", "check my email", "open my inbox", "go to gmail", "launch gmail", "show my emails", "open my mail", "read my emails", "i want to check my mail", "compose an email"], ["__dynamic__"]),
 "open_calendar": (["open google calendar", "launch google calendar", "show google calendar", "go to google calendar", "open my google calendar", "open calendar website", "take me to google calendar", "open calendar in browser"], ["__dynamic__"]),
 "system_control": (["increase the volume", "volume up", "turn the volume down", "make it louder", "lower the volume", "mute the sound", "unmute", "lock my computer", "lock the screen", "take a screenshot", "capture the screen", "shut down the computer", "restart the computer", "turn off my pc", "reboot the system", "cancel shutdown"], ["__dynamic__"]),
 "remember": (["remember that {fact}", "{fact}", "please remember {fact}", "i want you to know {fact}", "store this {fact}", "keep in mind {fact}", "save this about me {fact}", "update my profile {fact}"], ["__dynamic__"]),
 "recall": (["what's my name", "what do you remember about me", "what do you know about me", "do you remember my name", "what is my favorite color", "where do i live", "tell me what you remember", "what did i tell you about me", "who am i", "what's my favorite food"], ["__dynamic__"]),
 "summarize_document": (["summarize my document", "give me a summary of the pdf", "summarize the uploaded file", "what is this document about", "summarise my last document", "tldr of my pdf", "can you summarize the report", "create a summary of my file", "key points of my document", "make a short summary of the document"], ["__dynamic__"]),
 "document_qa": (["according to my document what is the conclusion", "ask my pdf a question", "search my document for the deadline", "in the uploaded file what does it say about budget", "find in my document the author name", "what does my pdf say about pricing", "answer from my document", "look inside my document for the main topic", "question about my uploaded document", "check my file and tell me the date mentioned"], ["__dynamic__"]),
 "code_help": (["write {code} in {lang_code}", "help me code {code}", "explain this code", "debug my code", "can you review my code", "show me an example of {code}", "how do i write {code}", "give me {code} in {lang_code}", "fix this python function", "what does this function do", "optimize my code", "code snippet for {code}"], ["__dynamic__"]),
 "run_command": (["run command {cmd}", "execute the command {cmd}", "run the {cmd} command", "execute {cmd}", "run authorized command {cmd}", "list the commands i can run", "what commands are authorized", "show available commands"], ["__dynamic__"]),
 "image_analysis": (["analyze this image", "what is in this picture", "describe this photo", "can you look at an image", "image understanding", "tell me what you see in my photo", "scan this picture", "identify objects in an image", "explain this screenshot", "i want to upload an image"], ["__dynamic__"]),
}


def expand(template, rng, limit=3):
    names = re.findall(r"{(\w+)}", template)
    if not names:
        return [template]
    combos = list(itertools.product(*[SLOTS[n] for n in names]))
    rng.shuffle(combos)
    return [template.format(**dict(zip(names, c))) for c in combos[:limit]]


def build():
    rng = random.Random(42)
    intents = []
    for tag, (templates, responses) in T.items():
        pats = []
        for t in templates:
            pats.extend(expand(t, rng))
        seen, uniq = set(), []
        for p in pats:
            if p.lower() not in seen:
                seen.add(p.lower())
                uniq.append(p)
        intents.append({"tag": tag, "patterns": uniq, "responses": [] if responses == ["__dynamic__"] else responses,
                        "dynamic": responses == ["__dynamic__"]})
    save_intents(intents)
    return intents


if __name__ == "__main__":
    data = build()
    print(f"Wrote {len(data)} intents / {sum(len(i['patterns']) for i in data)} patterns to {INTENTS_FILE}")
