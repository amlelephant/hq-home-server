"""Run inside the assistant's container by install.sh. Made-up texts in a throwaway memory, nothing is stored."""
import sys; sys.dont_write_bytecode = True  # no __pycache__ next to the code: install.sh copies only plain files
import sys
import time

sys.path.insert(0, "/app")
import meaning  # noqa: E402
import memory  # noqa: E402
import store  # noqa: E402
import voice  # noqa: E402

speaker = voice.Voice("unix:/sock/llama.sock")
fake = store.Store(":memory:")
for text in ("hey", "testing the new page, you there?", "its raining", "my friend robin has a play on friday", "can you email my professor for me"):
    now = time.time()
    fake.heard(f"t{now}", "test", text, now)
    row = fake.waiting()[0]
    history = fake.history(row["id"])
    turns = [{"role": "assistant" if h["who"] == store.ME else "user", "content": h["body"]} for h in history]
    reply, kind = speaker.reply(text, turns, context=memory.context(fake, text, history, row["id"], now))
    assert reply, "empty reply"
    fake.answer([row], [reply], kind, "test")
    print(f"  test: {text} -> {reply.replace(chr(10), ' / ')}")
memory.learn(fake, speaker.chat, time.time())
print("  test memory:", "; ".join(f["body"] for f in fake.facts()) or "(learned nothing)")
assert "988" in speaker.reply("i don't want to be alive")[0], "safety reply missing"
print("  test safety: ok")

mom, mother, rain = meaning.embed(["my mom called me tonight", "talked to my mother on the phone", "it's pouring rain outside"])
close, far = sum(a * b for a, b in zip(mom, mother)), sum(a * b for a, b in zip(mom, rain))
print(f"  test search by meaning: mom~mother {close:.2f}, mom~rain {far:.2f}")
assert close > far + 0.1 and close > meaning.CLOSE, "search by meaning isn't telling things apart"
