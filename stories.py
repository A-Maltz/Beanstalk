"""
Both stories, as data, written against the one template (template.py).

Each story has a character bible (fixed descriptions; the pictures are drawn
once and stored in the database by pregen.py) and 20 pages, one per template
slot. A page gives the words, the scene, who is in it, what the hero is
doing, the light, and `focus`: what the page needs the reader to see, which
the text is never allowed to cover.

Scenes are drawn ahead of time with a stand-in child (the bible's "hero"),
and for each book that stand-in is replaced by the child from the photo.
Pages with hero=None don't show the hero at all and are used as drawn.

Story text uses {name}, {their} and {them}. Pronouns are never the subject
of a verb, so he/she/they all read correctly.
"""

from dataclasses import dataclass, field

# The house style: every scene and every hero is drawn in exactly this
# style, so pre-drawn scenes and per-book edits match.
# The course's style line, word for word, then a few words that hold the
# palette and backgrounds steady. Same text in every call.
# One look for every picture, characters and backgrounds alike. "Painterly
# backgrounds" and "illustration" pulled the scenes toward a painted 2D
# storybook while the characters came out 3D (Nov 16), so the line now says
# render, and says what not to do.
STYLE = (
    "Modern 3D animated feature: rounded forms, large expressive eyes, soft "
    "rim light. A still frame from a modern 3D animated feature film, rendered "
    "in 3D (CGI) with soft global illumination and rich but soft colors. The "
    "backgrounds are rendered 3D sets in the same style as the characters. "
    "Not a painting or a 2D illustration: no brush strokes, no painted or "
    "watercolor texture, no outlines."
)

PRONOUNS = {
    "he": {"their": "his", "them": "him"},
    "she": {"their": "her", "them": "her"},
    "they": {"their": "their", "them": "them"},
}


@dataclass(frozen=True)
class Character:
    key: str
    name: str
    description: str
    # How the bible picture is posed, when the person default (full body,
    # body proportions for their age) doesn't fit, e.g. an object.
    pose: str = ""


@dataclass(frozen=True)
class StoryPage:
    number: int
    text: str
    scene: str
    hero: str | None          # What the hero does here; None = not in the picture.
    cast: tuple[str, ...] = ()
    light: str = "Warm, soft daylight."
    focus: tuple[str, ...] = ()  # Must stay visible: text never covers these.
    dark: bool = False        # Night scene: light text reads better.
    count: tuple[str, int] | None = None  # e.g. ("beans", 5), checked after drawing.
    # The hero is seen from behind or hidden (in the oven): the check doesn't
    # judge likeness or ask to see the hero, so it doesn't pay for retries.
    face_hidden: bool = False


@dataclass(frozen=True)
class Story:
    key: str
    title: str
    hero_role: str            # What the story calls its hero ("Jack").
    costume: str              # What the hero wears on every page.
    characters: tuple[Character, ...]
    pages: tuple[StoryPage, ...] = field(default=())

    def character(self, key: str) -> Character:
        return next(c for c in self.characters if c.key == key)

    def page(self, number: int) -> StoryPage:
        return self.pages[number - 1]

    def words(self, number: int, name: str, pronoun: str) -> str:
        p = PRONOUNS.get(pronoun, PRONOUNS["they"])
        return self.page(number).text.format(name=name, their=p["their"], them=p["them"])


BEANS = "exactly five beans and no others: one red, one blue, one gold, one purple and one green"

JACK = Story(
    key="jack",
    title="Jack and the Beanstalk",
    hero_role="Jack",
    costume="a rust-red linen tunic, brown trousers, a rope belt and worn leather boots",
    characters=(
        Character("hero", "the hero (stand-in)", "a friendly 7-year-old child with short tousled brown hair, wearing a rust-red linen tunic, brown trousers, a rope belt and worn leather boots"),
        Character("mother", "Mother", "a kind, tired-looking woman in her thirties, hair in a loose bun, wearing a patched sage-green dress and a cream apron"),
        Character("cow", "Milky-White", "a thin, gentle white dairy cow with one brown patch over her left eye and a frayed rope halter"),
        Character("old_man", "the old man", "a small, twinkly-eyed old man with a long white beard, a battered brown hat and a patched purple cloak"),
        Character("giant", "the giant", "an enormous, lumbering giant with a bushy red beard, a big round nose, a leather vest and huge boots; grumpy and silly rather than frightening"),
        Character("wife", "the giant's wife", "a very tall, kind-faced giantess with grey hair in a bun, a blue dress and a white apron"),
        Character("hen", "the hen", "a plump, glossy brown hen with a red comb"),
        # "A woman's face" plus the default full-body pose made the model draw
        # a woman's body and the safety filter blocked it (Nov 17); it's an
        # object with a carved face, said plainly.
        Character("harp", "the golden harp",
                  "a small magical golden harp, a musical instrument with shining strings; the top of its "
                  "curved frame is carved into a cheerful little face with rosy cheeks, like a ship's figurehead",
                  pose="The harp alone, an object (no body, arms or legs), standing upright on its base in "
                       "three-quarter view, evenly lit, on a plain light-gray background."),
    ),
    pages=(
        StoryPage(1, "Long ago, {name} and {their} mother had nothing left to sell but Milky-White.",
                  "A small, worn thatched cottage at the edge of a field. The hero and Mother stand by the door; Milky-White the cow stands by the fence.",
                  "standing beside Mother, looking up at her face, a little worried", ("mother", "cow"),
                  "Soft grey morning light, muted greens and browns.", ("the hero's face", "Mother's face", "the cow")),
        StoryPage(2, "One morning, Milky-White gave no milk at all. \"Take her to market and sell her,\" said Mother.",
                  "Inside the bare cottage kitchen, seen from the side. Mother hands the hero the cow's rope through the open doorway; Milky-White waits outside. The hero and Mother face each other in profile.",
                  "holding the cow's rope, face in profile, looking at Mother and nodding bravely", ("mother", "cow"),
                  "Warm light through the doorway.", ("the rope", "the cow")),
        StoryPage(3, "On the road, {name} met a strange little old man.",
                  "A dirt road winding through green fields, seen from the side of the road. The old man steps out from behind a tree to greet the hero, who leads Milky-White on her rope. The hero has stopped and turned toward the old man, seen in three-quarter profile.",
                  "stopped with the cow, head turned toward the old man, surprised and curious", ("old_man", "cow"),
                  "Bright late-morning sun.", ("the old man", "the hero")),
        StoryPage(4, "\"Five magic beans,\" said the old man. \"For one cow.\"",
                  f"Close view on the road. The old man holds out his open palm with {BEANS}, shiny and clearly separate. The hero leans in to look.",
                  "leaning in, eyes wide at the beans", ("old_man",),
                  "Bright sun, sparkle on the beans.", ("the five beans", "the old man's hand"), count=("beans", 5)),
        StoryPage(5, "{name} ran home with the beans. \"Beans!\" Mother cried. And out the window they went.",
                  f"Outside the cottage at dusk. Mother, angry, throws {BEANS} out of the window; they arc through the air into the garden. The camera is behind and beside the hero: we see the hero from behind in three-quarter view, head tipped back toward Mother at the window, so the hero's face is only partly visible.",
                  "seen from behind, looking up at Mother at the window, shoulders hunched, ashamed and sad, not smiling", ("mother",),
                  "Dusk: deep blue-violet sky, warm orange window glow.", ("the beans in the air", "Mother at the window"), dark=True, count=("beans", 5),
                  face_hidden=True),
        StoryPage(6, "That night, {name} went to bed hungry.",
                  "A tiny attic bedroom at night. The hero sits on a straw bed by a small window, moonlight falling in.",
                  "sitting on the bed, chin in hands, looking out of the window", (),
                  "Night: cool moonlight, a single candle.", ("the hero's face", "the window"), dark=True),
        StoryPage(7, "But in the morning, a giant beanstalk had grown right up into the sky!",
                  "The cottage garden at dawn. A gigantic twisting beanstalk with huge leaves rises from the garden and disappears into the clouds. The camera is behind the hero, low in the grass: we see the hero from behind, small, at the foot of the beanstalk, head tipped far back gazing up the stalk; the hero's face is not toward the camera. Only one beanstalk.",
                  "seen from behind, at the foot of the beanstalk, head tipped far back gazing up it in wonder", (),
                  "Dawn: pink and gold sky, mist on the grass.", ("the beanstalk", "the hero"), face_hidden=True),
        StoryPage(8, "Up and up {name} climbed, past the birds and into the clouds.",
                  "High up the beanstalk among the clouds, the cottage tiny far below. The hero climbs, gripping a giant leaf, seen from the side, face in profile turned up toward the top of the stalk. Only this one beanstalk, nothing else growing in the sky.",
                  "climbing, face in profile turned upward, determined", (),
                  "Bright sky, soft clouds.", ("the hero", "the tiny cottage far below")),
        StoryPage(9, "At the top stood an enormous castle.",
                  "Above the clouds, a long cloud road leads to a towering stone castle with a huge door. The camera is behind the hero: we see the hero from behind, tiny on the road in the foreground, facing the castle and gazing up at it.",
                  "seen from behind, facing the castle and gazing up at it in awe", (),
                  "Golden afternoon light.", ("the castle", "the hero"), face_hidden=True),
        StoryPage(10, "A giant woman opened the door. \"Quick, come in and eat,\" she said kindly, \"before my husband comes home.\"",
                  "Inside the giant's kitchen, seen from a low camera near the floor, at the child's eye level. Everything is built for giants: the child is tiny, about as tall as the giantess's shoe. The giant's wife is so enormous that only part of her fits in the frame: her huge kneeling knee and apron fill one side, and her giant hand reaches down from above, holding out a loaf of bread as big as the child. Her kind face looks down from high in the top of the frame. A wooden chair leg behind is as thick as a tree trunk.",
                  "reaching up to take the bread, looking up at her, smiling shyly", ("wife",),
                  "Warm firelight.", ("the giant's wife's huge hand and face", "the bread", "how tiny the hero is")),
        StoryPage(11, "BOOM, BOOM, BOOM! \"Fee-fi-fo-fum!\" roared the giant. {name} hid in the oven.",
                  "The giant's kitchen. The giant stomps in through the huge doorway, sniffing the air. The hero is hidden INSIDE the giant's huge oven: the oven door is open only a crack, and through the dark gap we see just the hero's eyes and part of the face, watching the giant. The rest of the hero is out of sight inside the oven. The giant faces away from the oven.",
                  "hidden inside the oven, only the eyes and part of the face visible through the crack, watching the giant, frightened", ("giant",),
                  "Dramatic warm light from the fire.", ("the giant", "the crack in the oven door"), face_hidden=True),
        StoryPage(12, "The giant counted his gold, and soon he was snoring.",
                  "The giant asleep in a huge chair at the table, bags of gold coins on the table. The hero tiptoes out from the oven in the foreground.",
                  "tiptoeing, finger to lips", ("giant",),
                  "Dim, cozy firelight.", ("the sleeping giant", "the bags of gold")),
        StoryPage(13, "{name} grabbed a bag of gold and ran!",
                  "Side view: the hero runs from left to right across the cloud road, away from the castle behind on the left, clutching a bag of gold coins, body in profile, looking back over a shoulder at the castle.",
                  "running in profile, clutching a bag of gold, glancing back over a shoulder at the castle, excited and nervous", (),
                  "Bright, airy sky.", ("the bag of gold", "the hero")),
        StoryPage(14, "Mother hugged {them} tight. Now they had enough to eat.",
                  "Back in the cottage garden, seen from the side, Mother hugs the hero; both have their eyes closed, cheek to cheek, smiling; gold coins spill from the bag at their feet.",
                  "hugging Mother tight, eyes closed, smiling, face pressed to her shoulder", ("mother",),
                  "Warm golden afternoon.", ("the hug", "the gold")),
        StoryPage(15, "Up the beanstalk {name} went again, and found the giant's hen that laid golden eggs.",
                  "The giant's table. A plump brown hen sits beside a shining golden egg. The hero reaches for the hen while the giant sleeps far in the background.",
                  "reaching gently for the hen, amazed", ("hen", "giant"),
                  "Warm firelight with a golden glow from the egg.", ("the hen", "the golden egg")),
        StoryPage(16, "Then {name} took the golden harp. \"Master! Master!\" it sang, and the giant woke up!",
                  "The giant's hall. The hero runs holding the small golden harp, which sings with musical notes in the air (no letters). The giant, just waking, rises from his chair behind.",
                  "running with the harp under one arm, alarmed", ("harp", "giant"),
                  "Dramatic firelight.", ("the golden harp", "the giant waking")),
        StoryPage(17, "Down the beanstalk {name} raced, with the giant close behind.",
                  "Wide side view of the beanstalk among the clouds: in the foreground the hero slides down the stalk feet first, both arms and legs wrapped around it like a fireman's pole, body in profile. Higher up the same beanstalk, the whole giant, small with distance, climbs down after the hero, both hands and both boots gripping the stalk.",
                  "sliding down feet first, arms and legs wrapped around the stalk, head turned up toward the giant above, frightened", ("giant",),
                  "Wind-swept bright sky.", ("the hero", "the giant climbing down")),
        StoryPage(18, "\"Mother! The axe!\" {name} shouted.",
                  "The cottage garden: Mother runs out of the cottage holding an axe toward the hero, who has just jumped off the bottom of the beanstalk.",
                  "landing at the foot of the beanstalk, turned toward Mother, shouting urgently, one arm reaching for the axe", ("mother",),
                  "Bright midday light.", ("the axe", "Mother")),
        StoryPage(19, "Chop, chop, CRASH! Down came the beanstalk, and the giant scrambled back into the clouds, never to return.",
                  "The beanstalk toppling sideways across the sky, leaves flying; far up in the clouds, the small figure of the giant clambering back up out of sight. The hero holds the axe, Mother beside.",
                  "holding the axe, turned toward the beanstalk, watching it fall, amazed", ("mother", "giant"),
                  "Bright day, dust and leaves in the air.", ("the falling beanstalk", "the hero")),
        StoryPage(20, "And {name}, Mother and the golden hen lived happily ever after.",
                  "The cottage, now mended and cheerful, with a garden full of flowers. The hero and Mother sit on the doorstep; the hen and a golden egg beside them; Milky-White grazes nearby.",
                  "sitting on the doorstep, smiling happily", ("mother", "hen", "cow"),
                  "Golden sunset.", ("the hero's face", "Mother's face", "the hen")),
    ),
)

RED = Story(
    key="red",
    title="Little Red Riding Hood",
    hero_role="Little Red Riding Hood",
    costume="a bright red hooded cape over a simple cream dress-tunic, brown boots",
    characters=(
        Character("hero", "the hero (stand-in)", "a friendly 7-year-old child with short brown hair, wearing a bright red hooded cape (hood down) over a cream tunic and brown boots"),
        Character("mother", "Mother", "a cheerful woman in her thirties with curly dark hair under a headscarf, wearing a mustard-yellow dress and a white apron"),
        Character("grandma", "Grandma", "a small, rosy-cheeked grandmother with white hair in a bun, round spectacles and a lilac shawl"),
        Character("wolf", "the wolf", "a lanky grey wolf with a long snout, big ears, yellow eyes and a sly grin; cartoonish and more silly than scary"),
        Character("woodcutter", "the woodcutter", "a tall, kind woodcutter with a short black beard, a green checked shirt and a wooden-handled axe"),
    ),
    pages=(
        StoryPage(1, "Once upon a time, {name} lived at the edge of a great forest, and always wore a red cape that Grandma had sewn.",
                  "A cozy village cottage at the edge of a forest, flowers by the door. The hero twirls in the red cape on the path.",
                  "twirling happily in the red cape", (),
                  "Bright spring morning.", ("the hero's face", "the red cape")),
        StoryPage(2, "\"Grandma is ill,\" said Mother. \"Take her this basket, and stay on the path.\"",
                  "The cottage kitchen. Mother hands the hero a wicker basket with bread, a cake and a jar of honey, wagging a finger kindly.",
                  "taking the basket, nodding", ("mother",),
                  "Warm kitchen light.", ("the basket", "Mother's face")),
        StoryPage(3, "So {name} set off into the woods.",
                  "A sunlit forest path winding between tall trees. The hero walks along it carrying the basket.",
                  "walking along the path with the basket, cheerful", (),
                  "Dappled sunlight through leaves.", ("the hero", "the path")),
        StoryPage(4, "The path was lined with flowers of every color.",
                  "Wide view of the forest path bordered by bright wildflowers; the hero pauses to admire them.",
                  "pausing on the path, admiring the flowers", (),
                  "Soft golden light.", ("the flowers", "the hero")),
        StoryPage(5, "Out from behind a tree stepped a wolf. \"Good morning,\" he said with a toothy grin.",
                  "The forest path. The wolf leans out from behind a thick tree trunk, grinning; the hero stops, surprised.",
                  "stopping on the path, surprised but polite", ("wolf",),
                  "Dappled light, slightly cooler shadows.", ("the wolf's face", "the hero's face")),
        StoryPage(6, "\"Where are you going?\" asked the wolf. \"To Grandma's house,\" said {name}.",
                  "The wolf and the hero talking on the path; the wolf bends down, paws behind his back.",
                  "answering the wolf, pointing down the path", ("wolf",),
                  "Dappled forest light.", ("the wolf", "the hero")),
        StoryPage(7, "\"Why not pick Grandma some flowers?\" said the wolf. So {name} wandered off the path.",
                  "A flowery clearing off the path. The hero picks flowers; in the background the wolf slinks away between the trees.",
                  "kneeling, picking flowers happily", ("wolf",),
                  "Bright sun in the clearing.", ("the flowers", "the wolf slinking away")),
        StoryPage(8, "But the wolf ran straight to Grandma's house.",
                  "The wolf racing along a forest path toward a small cottage visible in the distance.",
                  None, ("wolf",),
                  "Late morning, long shadows.", ("the wolf", "Grandma's cottage")),
        StoryPage(9, "Knock, knock. \"It's me,\" he called in a squeaky voice.",
                  "Grandma's cottage door with a round window and ivy. The wolf knocks, a paw raised, trying to look innocent.",
                  None, ("wolf",),
                  "Soft daylight.", ("the wolf", "the door")),
        StoryPage(10, "Grandma took one look and hid in the wardrobe. The wolf put on her nightcap and jumped into bed.",
                  "Grandma's bedroom. Grandma peeks out from a wardrobe, shocked; the wolf, wearing her frilly nightcap, climbs into her bed.",
                  None, ("grandma", "wolf"),
                  "Warm indoor light.", ("Grandma peeking out", "the wolf in the nightcap")),
        StoryPage(11, "When {name} arrived with the flowers, the door was wide open.",
                  "Outside Grandma's cottage. The hero arrives holding the basket and a bunch of flowers, puzzled at the open door.",
                  "holding flowers and basket, puzzled", (),
                  "Afternoon light.", ("the open door", "the hero's face")),
        StoryPage(12, "\"Grandma, what big eyes you have!\" \"All the better to see you with.\"",
                  "Grandma's bedroom. The wolf in the nightcap lies in bed with the covers up to his snout, huge eyes; the hero stands at the bedside.",
                  "standing at the bedside, peering closely", ("wolf",),
                  "Dim, cozy light from a small window.", ("the wolf's eyes", "the hero's face")),
        StoryPage(13, "\"Grandma, what big ears you have!\" \"All the better to hear you with.\"",
                  "Close view across the bed: the wolf's enormous ears poke out of the nightcap; the hero leans back, suspicious.",
                  "leaning back, suspicious", ("wolf",),
                  "Dim, cozy light.", ("the wolf's ears", "the hero's face")),
        StoryPage(14, "\"Grandma, what big teeth you have!\" \"All the better to EAT you with!\"",
                  "The wolf throws off the covers and leaps up on the bed, showing big silly teeth; the hero jumps back.",
                  "jumping back, startled", ("wolf",),
                  "Sudden dramatic light.", ("the wolf's teeth", "the hero")),
        StoryPage(15, "{name} dodged and ran around the room, shouting \"HELP!\"",
                  "Grandma's room in a tumble: the hero dashes around a table, the wolf tripping over the nightgown behind.",
                  "running and shouting for help", ("wolf",),
                  "Bright window light.", ("the hero", "the wolf")),
        StoryPage(16, "A woodcutter heard the shout and came running.",
                  "The forest outside the cottage. The woodcutter runs toward the cottage with his axe on his shoulder.",
                  None, ("woodcutter",),
                  "Afternoon forest light.", ("the woodcutter", "the cottage")),
        StoryPage(17, "The wolf took one look at him and fled into the forest, never to be seen again.",
                  "The cottage doorway. The woodcutter stands in the door; the wolf bolts away into the trees, tail between his legs. The hero watches from inside.",
                  "watching from inside the doorway, relieved", ("woodcutter", "wolf"),
                  "Bright afternoon.", ("the wolf running away", "the woodcutter")),
        StoryPage(18, "Out of the wardrobe came Grandma, safe and sound.",
                  "Grandma's room. Grandma steps out of the wardrobe and hugs the hero tightly.",
                  "hugging Grandma, eyes closed with relief", ("grandma",),
                  "Warm, golden indoor light.", ("Grandma's face", "the hero's face")),
        StoryPage(19, "They all shared the cake from the basket, and Grandma felt much better.",
                  "Grandma's kitchen table: Grandma, the woodcutter and the hero share cake and tea, flowers in a jug.",
                  "eating cake, laughing", ("grandma", "woodcutter"),
                  "Warm late-afternoon light.", ("the faces around the table", "the cake")),
        StoryPage(20, "And {name} walked home along the path, and never strayed from it again.",
                  "The forest path at sunset. The hero walks home with the empty basket, waving back at Grandma's cottage in the distance.",
                  "walking home, waving back over a shoulder", (),
                  "Golden sunset light.", ("the hero", "Grandma's cottage")),
    ),
)

STORIES = {JACK.key: JACK, RED.key: RED}
DEFAULT_STORY = JACK.key

for _story in STORIES.values():
    assert len(_story.pages) == 20 and [p.number for p in _story.pages] == list(range(1, 21)), _story.key
    for _page in _story.pages:
        assert all(k in {c.key for c in _story.characters} for k in _page.cast), (_story.key, _page.number)
