"""Demo content for local development.

    python seed.py            # create demo data if the database is empty
    python seed.py --reset    # wipe and recreate everything

Never run this against production.
"""
import os
import secrets
import sys
from datetime import timedelta

from tools.make_covers import make_cover, make_icons

from app import create_app
from extensions import db
from models import (
    Access,
    Admin,
    AdminLog,
    Payment,
    ReadingProgress,
    Season,
    Story,
    Unit,
    utcnow,
    unique_slug,
)
from utils import make_order_reference, normalize_phone, recompute_free_units

DEMO_PHONE = "0712 345 678"


def P(*paragraphs):
    return "\n\n".join(p.strip() for p in paragraphs)


STORIES = [
    {
        "title": "Mzimu wa Bahari",
        "writer": "Neema Mushi",
        "type": "series",
        "price": 3000,
        "free_episodes": 2,
        "published_days": 2,
        "cover": ("#0E3B4A", "#F5A524", "#F3F7F8"),
        "synopsis": (
            "Kilwa, pwani ya kusini. Zainabu anasikia sauti ikimwita kutoka chini ya bahari "
            "kila usiku wa mwezi mpevu. Kijiji kinasema ni mzimu. Bibi yake anajua ukweli: "
            "sauti ile inahusiana na ahadi iliyovunjwa miaka arobaini iliyopita. Kila episode "
            "inamvuta Zainabu karibu na siri ya familia yake — na karibu na bahari inayotaka "
            "kurudishiwa kile ilichokopeshwa."
        ),
        "seasons": [
            (
                "Sauti ya Bahari",
                [
                    (
                        "Sauti Kutoka Mizani",
                        P(
                            "Zainabu alizaliwa usiku ambao bahari ilikataa kutulia. Mama yake alisema mawimbi yalipanda hadi mlangoni na kurudi bila kuacha maji. Kijiji kizima kilikesha, wakiomba mizimu ipite. Asubuhi, mtoto alilia, na bahari ikanyamaza kama mtu aliyemaliza kusema jambo zito.",
                            "Miaka ishirini na miwili baadaye, Zainabu alikuwa akirudi kutoka shule ya sekondari ya Kilwa Masoko. Alipita kando ya ufuo, miguu yake ikifuata mstari wa maji. Ndipo alipoisikia: sauti nyororo, kama mtu anayeimba chini ya mchanga. Alisimama. Sauti ikarudia jina lake.",
                            "“Zainabu… njoo upate kile kilichobaki.”",
                            "Alikimbia hadi nyumbani kwa bibi yake, Mwanaisha, ambaye alikuwa akikata vitunguu vya nazi nyuma ya nyumba. Bibi hakushangaa. Alimtazama kwa muda mrefu, kisha akasema: “Umeanza kusikia? Basi hakuna kurudi nyuma.”",
                            "Usiku huo, Zainabu aliota mtu mrefu mwenye uso usio na sura akisimama kwenye maji hadi kiunoni, akimpa kitu kilichofungwa kwa kitambaa chekundu.",
                        ),
                    ),
                    (
                        "Bahari Iliyokasirika",
                        P(
                            "Siku ya tatu baada ya sauti kuanza, bahari iligeuka rangi. Samaki walionekana wakielea juu ya maji, kama wakikimbia kitu kisichoonekana. Wavuvi walirudi mapema na nyavu tupu. Mzee Juma, kiongozi wa wavuvi, alisema hii si hali ya kawaida.",
                            "“Bahari ina hasira,” alisema, akiketi kwenye gogo la mkoko. “Kuna kitu tulichosahau kulipa.”",
                            "Wanakijiji walianza kukusanyika kila jioni kwenye uwanja wa mihogo. Baadhi walitaka kumtoa Zainabu kwa mizimu, wakiamini yeye ndiye aliyemleta mzimu. Wengine walisema ni adhabu kwa ujenzi wa hoteli mpya kando ya ufuo, iliyozuia njia ya maji.",
                            "Zainabu alikaa kimya. Lakini usiku, alichukua tochi na kuteremka hadi kwenye maji. Sauti ilikuwa karibu zaidi kuliko alivyotarajia — na safari hii ilielekea kwenye jiwe kubwa lililofichwa na mawimbi, pale ambapo babu yake alizikwa.",
                        ),
                    ),
                    (
                        "Kivuli cha Zamani",
                        P(
                            "Chini ya jiwe, Zainabu alipata sanduku dogo la chuma, limejaa kutu. Ndani yake kulikuwa na jarida la babu yake, Mussa, na kifungo cha dhahabu kilichofungwa kwa ngozi. Jarida lilikuwa limeandikwa kwa mkono mdogo sana, kama mtu aliyeogopa kuandika kwa sauti.",
                            "“Tulimpa bahari ahadi,” babu aliandika. “Tuliahidi kwamba dhahabu ya kwanza itarudi kwa wale waliotuwezesha kuipata. Lakini tuligawana na kusahau. Sasa mzimu unadai.”",
                            "Zainabu alisoma kurasa hadi asubuhi. Aligundua kwamba mzimu si roho ya mtu mmoja. Ni jina la kizazi kizima kilichovunja ahadi. Na yeye, kwa bahati mbaya, alikuwa mwisho wa ukoo uliobeba deni hilo.",
                            "Alipoinua kichwa, alimwona mtu amesimama mlangoni. Mwanaisha, bibi yake, alikuwa amevaa vazi jeusi na kushika kisu cha kuchimbia. “Sasa unajua,” alisema. “Njoo. Tutamaliza kile waliokianzisha.”",
                        ),
                    ),
                    (
                        "Ahadi ya Mzimu",
                        P(
                            "Walitembea hadi kwenye ufuo wa Kivinje, mahali ambapo babu alikuwa amezama miaka arobaini iliyopita. Bibi alimweleza kila kitu: dhahabu ile ilikuwa ya jumuiya, lakini wazee waligawana na kuihamishia Mombasa. Tangu siku hiyo, bahari ilianza kuchukua watu kila msimu.",
                            "“Tunatakiwa kurudisha,” Zainabu alisema.",
                            "Bibi alicheka kwa uchungu. “Kurudisha nini? Dhahabu imeisha. Waliobaki ni sisi tu.”",
                            "“Mzimu haudai dhahabu. Unadai ukweli.”",
                            "Zainabu alichukua jarida na kifungo, akaviweka juu ya jiwe. Kisha akasema kwa sauti iliyosikika hadi kwa wavuvi waliokuwa wakishuhudia kwa mbali: “Kila kitu kilichochukuliwa, tutakirudisha kwa jina la wote waliokosekana. Na tutaandika historia hii mahali ambapo hakuna mawimbi yatakayoweza kuifuta.”",
                            "Bahari ikatulia. Lakini kabla ya kupumzika, mawimbi yalimletea Zainabu kitu kingine: bahasha iliyofungwa kwa ngozi, yenye jina la mama yake. Ilikuwa haijafunguliwa.",
                        ),
                    ),
                ],
            ),
            (
                "Siri ya Kisiwa",
                [
                    (
                        "Kurudi kwa Mawimbi",
                        P(
                            "Barua ile ilikuwa na nusu ya ramani ya kisiwa kidogo kinachojulikana kama Fungu la Mzimu. Nusu nyingine ilikuwa imechomwa moto. Zainabu alijua ni ishara: kila kizazi kilipaswa kukamilisha sehemu yake.",
                            "Mwezi mmoja baadaye, mashua ndogo iliondoka Kilwa kabla ya mapambazuko. Ndani yake walikuwa Zainabu, bibi yake, na Juma, kijana aliyekuwa akisoma uhandisi baharini Dar es Salaam. Juma hakuamini mizimu, lakini aliamini ramani.",
                            "Walipofika kisiwani, walikuta msikiti mdogo uliojengwa kwa mawe ya matumbawe. Mlango wake ulikuwa wazi. Ndani, kuta zilikuwa zimeandikwa majina ya wavuvi wote waliokufa baharini tangu 1963 — pamoja na jina la babu yake Zainabu, ingawa mwili wake haukupatikana.",
                        ),
                    ),
                    (
                        "Siri ya Kisiwa",
                        P(
                            "Nyuma ya msikiti kulikuwa na kisima kikavu. Chini ya kisima, Juma alipata sanduku la pili. Ndani yake kulikuwa na vitabu vya hesabu vya jumuiya, vilivyoandikwa kwa mkono kwa miaka mingi. Kila ukurasa ulionyesha kiasi kidogo cha dhahabu kilichotolewa na kurudishwa.",
                            "“Hii si dhahabu ya wizi,” Juma alisema, akisoma kwa mshangao. “Ni mfumo wa akiba. Kila mvuvi alichangia, na kila familia ilipata sehemu yake. Mtu mmoja alivunja mfumo.”",
                            "Jina la mtu yule lilikuwa limefutwa kwa wino mweusi. Lakini kwenye ukurasa wa mwisho, kwa herufi ndogo, kulikuwa na maneno: “Ndugu yake Mwanaisha anajua.”",
                            "Zainabu alimgeukia bibi yake. Mwanaisha alikuwa amekaa kwenye kivuli, machozi yakimtiririka. “Ni baba yako,” alisema. “Ndio aliyeichukua dhahabu. Na ndio sababu mama yako alikufa akizaliwa wewe — alijua ukweli, na bahari haikusamehe.”",
                        ),
                    ),
                    (
                        "Nyota ya Bahari",
                        P(
                            "Usiku huo, wakiwa wameketi kwenye mchanga wa kisiwa, Zainabu alimwomba bibi yake kumweleza kila kitu kuhusu mama yake. Mwanaisha alisema mama yake alikuwa mwanamke jasiri aliyekataa kuficha siri, na kwamba alikuwa ameandika barua nyingine — ile iliyofungwa kwa ngozi.",
                            "Barua ilikuwa ndefu. Ilieleza kwamba baba yake, kabla ya kufa, alikiri na kurudisha sehemu ya dhahabu kwa wazee wa kijiji. Lakini wazee waliamua kuificha badala ya kuisambaza, wakiogopa aibu. Mama yake alitaka kila kitu kiwekwe hadharani.",
                            "“Nilikuwa mjamzito,” mama aliandika. “Nikawa na hofu kwamba bahari itanichukua kabla ya kukuona. Kama utasoma barua hii, jua kwamba sikuwa na hatia. Na jua kwamba nyota iliyoanguka usiku nilipokuzaliwa si ishara ya mzimu. Ni ishara ya mwanzo mpya.”",
                            "Zainabu alikunja barua na kuiweka kifuani. Alipoinuka, aliona nyota moja ikiteleza angani, ikielekea Kilwa.",
                        ),
                    ),
                    (
                        "Mzimu Hana Sura",
                        P(
                            "Walirudi Kilwa na vitabu, barua na ukweli. Wanakijiji walikusanyika uwanjani. Zainabu alisoma kila jina, kila kiasi, kila mwaka. Wazee waliokuwepo wakati wa wizi walisimama mbele ya watu na kuomba msamaha.",
                            "Bahari haikupiga kelele. Ilikuwa kimya kwa siku tatu, kisha samaki walirudi. Wavuvi walianza kuimba tena wanapovuta nyavu. Lakini Zainabu hakurudi kuwa mvuvi. Alianzisha maktaba ndogo ya historia ya kijiji, na kila mtoto aliyekuja alisoma kuhusu wale waliokufa baharini.",
                            "Siku moja, msichana mdogo alimwuliza: “Mzimu ulikuwa mtu gani?”",
                            "Zainabu alitazama bahari na akacheka. “Mzimu hana sura. Ni jina tunalopewa na kitu tusichokitaka kukumbuka. Lakini ukikikumbuka kwa ujasiri, hakina nguvu tena.”",
                            "Jioni hiyo, wakati jua lilipozama, Zainabu alisikia sauti ile mara ya mwisho. Ilikuwa ikimwita kwa upole, kama rafiki wa zamani. Alijibu kwa kichwa tu, na sauti ikatoweka ndani ya mawimbi.",
                        ),
                    ),
                ],
            ),
        ],
    },
    {
        "title": "The Last Matatu",
        "writer": "Juma Ally",
        "type": "single",
        "price": 1500,
        "published_days": 11,
        "cover": ("#3A2A1E", "#F5A524", "#FFF6E8"),
        "synopsis": (
            "Msafiri, dereva wa matatu wa mwisho kwenye njia ya Kariakoo–Mbagala, "
            "anagundua kwamba abiria wake wa mwisho kila usiku ni mtu ambaye alikufa "
            "miaka mitatu iliyopita. Hadithi fupi kuhusu deni, msamaha na safari ya "
            "mwisho ya usiku mmoja."
        ),
        "seasons": [
            (
                "",
                [
                    (
                        "The Last Matatu",
                        P(
                            "Msafiri closed the matatu door at 11:47 p.m., two minutes ahead of the city council's new curfew. The bus was almost empty. A woman in a black kitenge sat by the window, a paper bag on her lap. She was the only passenger who had not argued about the fare.",
                            "“Mbagala?” he asked.",
                            "“Mbagala,” she said, and smiled like someone who had been waiting a long time.",
                            "He had driven this route for fourteen years. He knew every pothole between Kariakoo and the last stop, every guard who waved him through, every drunk who fell asleep and had to be woken at the terminal. He did not know this woman.",
                            "The radio played a slow taarab song. Rain began, soft at first, then loud enough to drown the engine. Msafiri checked his mirror. The woman was still there, holding the paper bag with both hands, her reflection pale in the glass.",
                            "“You are not going to ask me why I am travelling so late?” she said.",
                            "“It is not my business,” he said.",
                            "“It is your business tonight.”",
                            "She opened the bag. Inside was a small notebook, the kind schoolchildren use, and a bundle of fifty-shilling notes tied with a rubber band. She placed them on the seat beside her.",
                            "“Three years ago you picked me up at this same stop,” she said. “I had no money. You let me ride for free. You said, ‘Pay me the next time you see me.’”",
                            "Msafiri's hands tightened on the steering wheel. He remembered a woman in a green dress, a hospital bracelet on her wrist, crying quietly all the way to Mbagala. He had forgotten her the next morning. Drivers forget.",
                            "“I never saw you again,” he said.",
                            "“No. I died that week. But I owe you.”",
                            "He wanted to laugh, or pray, or stop the bus. Instead he kept driving. The road was empty. The rain turned the streetlights into long yellow lines. He thought of his own mother, who had died owing a neighbour two thousand shillings for sugar and maize flour, and who had made him promise to pay it back.",
                            "“The fare was five hundred,” he said.",
                            "“The rest is interest,” she said. “And a message. Tell your daughter not to wait for a man who does not come back. Tell her to take the bus herself.”",
                            "At the terminal, he turned around. The seat was empty. The notebook and the money were still there. On the first page, in a child's handwriting, was a name: Neema. The same name as his daughter.",
                            "Msafiri sat in the dark bus until the rain stopped. Then he counted the money. It was exactly enough for a bus ticket to Dodoma, where his daughter had been living with her aunt for two years, waiting for him to visit.",
                            "He bought the ticket at six the next morning. He did not tell anyone why. Some fares, he had learned, are collected in another currency.",
                        ),
                    ),
                ],
            )
        ],
    },
    {
        "title": "Nyota ya Mwezi",
        "writer": "Asha Kimaro",
        "type": "parts",
        "price": 2500,
        "published_days": 4,
        "cover": ("#2B2D6E", "#F5A524", "#F6F5FF"),
        "synopsis": (
            "Rehema, msichana wa kijiji cha Mto wa Mbu, anapata nafasi ya kusoma "
            "astronomia darasani Nairobi. Lakini kila hatua mbele inamaanisha kuacha "
            "kitu nyuma: shamba la mama yake, rafiki yake wa utotoni, na ndoto ya "
            "kijiji kwamba msichana mzuri hana haja ya kusoma mbali. Hadithi ya sehemu "
            "tano kuhusu ndoto, deni na kurudi nyumbani."
        ),
        "seasons": [
            (
                "",
                [
                    (
                        "Darasani Kijijini",
                        P(
                            "Darasani la Mto wa Mbu, mwalimu Mwakalinga alikuwa akichora duara la jua ubaoni. Rehema alikuwa mstari wa mwisho, akichora nyota kwenye ukurasa wa nyuma wa daftari lake. Alikuwa akijua kwamba nyota hazikai mahali pamoja, lakini hakuwa na mtu wa kumweleza kwa nini.",
                            "Siku hiyo mwalimu aliwaambia wanafunzi kwamba shule ya Nairobi ilikuwa ikitafuta wanafunzi wa fizikia. Rehema alisikia tu neno “Nairobi” na akahisi kitu kizito kifuani. Alijua hakuna pesa. Alijua mama yake alihitaji msaada shambani. Lakini aliamua kuomba fomu.",
                            "Fomu ilikuwa ndefu. Swali la mwisho lilikuwa: “Kwa nini unataka kusoma astronomia?” Alikaa chini ya mti wa mipapai na kuandika sentensi moja tu: “Kwa sababu nyota zinaonekana kutoka kila mahali, lakini hakuna mtu anayeziona vizuri kutoka kwetu.”",
                            "Hakumweleza mama yake. Alificha fomu chini ya godoro, kama watoto wanavyoficha vitu vidogo vya matumaini.",
                        ),
                    ),
                    (
                        "Barua Iliyochelewa",
                        P(
                            "Barua ilifika miezi mitatu baadaye, wakati wa mvua za masika. Mtu aliyekuwa akisafiri kwa baiskeli kutoka Arusha alileta bahasha yenye muhuri wa Nairobi. Mama yake Rehema alikuwa shambani. Rehema alifungua bahasha kwa mikono iliyotetemeka.",
                            "Alichaguliwa. Nafasi moja kati ya wanafunzi arobaini na watano. Gharama za masomo zililipwa, lakini safari na vitu vya kibinafsi havikuwa. Rehema alisoma barua mara tatu, kisha akaiweka kwenye sanduku la sukari na kufunga kifuniko.",
                            "Jioni, mama yake alirudi akiwa amechoka. Alimtazama Rehema na akasema, “Una habari?”",
                            "“Nimechaguliwa,” Rehema alisema.",
                            "Mama hakushangaa. Aliketi, akamwagilia maji ya kunywa, kisha akasema, “Baba yako alisema elimu ni urithi pekee ambao mtu hawezi kuiba. Lakini hapa kijijini, msichana anayesoma mbali anaitwa mgeni. Utaenda, lakini utarudi.”",
                            "Rehema alikumbatia mama yake. Hakumwambia kwamba hakuwa na pesa ya basi.",
                        ),
                    ),
                    (
                        "Safari ya Kwanza",
                        P(
                            "Pesa ilikusanywa na wanakijiji. Mzee Mwinyi alitoa elfu tano, mwalimu Mwakalinga alitoa elfu tatu, na rafiki yake Rehema, Amina, alitoa kikapu cha mayai aliyokuwa akiuza shuleni. Rehema alilia alipopanda basi la Arusha–Nairobi, si kwa huzuni tu, bali kwa aibu ya kuwa mzigo kwa wengine.",
                            "Nairobi ilikuwa sauti kubwa isiyokoma. Rehema alikaa chumba cha kulala cha wanafunzi wanne, akajifunza kutumia lifti, na akagundua kwamba darasa lake lilikuwa na wanafunzi kutoka nchi sita. Mwalimu wake wa kwanza alimwambia: “Unajua kuuliza maswali. Hiyo ni zawadi kubwa kuliko alama zako.”",
                            "Lakini kila usiku, alipofunga macho, alisikia sauti ya mama yake akimwita kutoka shambani. Alianza kumwandikia barua kila wiki. Mara nyingi hakuzituma, kwa sababu alihofia kumwambia ukweli: kwamba alikuwa akijisikia mpweke zaidi ya alivyotarajia.",
                        ),
                    ),
                    (
                        "Mwezi wa Mwisho",
                        P(
                            "Mnamo mwezi wa tano, Rehema alipewa kazi ya kufuatilia njia ya mwezi kwa darubini. Alifanya kazi usiku kucha, akirekodi mabadiliko madogo ya mwangaza. Mwalimu wake alisema data yake ilikuwa nzuri kiasi cha kuwasilishwa kwenye mkutano wa wanafunzi wa Afrika Mashariki.",
                            "Siku moja kabla ya mkutano, alipokea simu. Mama yake alikuwa mgonjwa. Alisafiri usiku kucha, akafika Mto wa Mbu asubuhi. Mama alikuwa amelala, akiwa ameshikilia barua moja ambayo Rehema alikuwa amemwandikia lakini hakuituma.",
                            "“Nilijua utarudi,” mama alisema. “Lakini nilikuwa na hofu kwamba utarudi ukiwa umeacha ndoto yako mlangoni.”",
                            "Rehema aliketi kando ya kitanda na kumweleza kuhusu mwezi. Mama alisikiliza kwa macho yaliyofunguliwa, kama mtoto anayesikia hadithi ya kwanza. Alipomaliza, mama alisema, “Basi ndoto yako si ya mbali. Ni ya hapa. Wewe utaifanya ionekane kutoka kwetu.”",
                        ),
                    ),
                    (
                        "Nyota ya Rehema",
                        P(
                            "Rehema alirudi Nairobi siku mbili baadaye. Alibadilisha mada ya wasilisho lake. Badala ya kueleza data tu, alianza na picha ya kijiji chake usiku, bila umeme, na watoto wakitazama anga. Alisema: “Sayansi haipaswi kuanza na darubini. Inapaswa kuanza na swali la mtoto anayetazama juu.”",
                            "Wanafunzi walipiga makofi kwa muda mrefu. Baada ya mkutano, mwalimu mmoja kutoka Tanzania alimwomba kushirikiana kuanzisha klabu ya sayansi vijijini. Rehema alikubali, kwa sharti moja: kila klabu ipate darubini moja, hata ndogo.",
                            "Miaka miwili baadaye, Mto wa Mbu ilikuwa na klabu ya nyota yenye wanafunzi arobaini. Mama yake Rehema alikuwa mwenyekiti, akikata majani ya shamba mchana na kusoma nyota jioni. Amina alikuwa mwalimu wa klabu.",
                            "Usiku mmoja, Rehema alipiga simu nyumbani. Mama alisema, “Nyota yako iko wapi?”",
                            "Rehema alitazama anga la Nairobi, akatafuta nyota ile ile waliyokuwa wakiiona kijijini. “Ipo hapa,” alisema. “Inaonekana kutoka kila mahali. Lakini sasa tunajua jina lake.”",
                        ),
                    ),
                ],
            )
        ],
    },
    {
        "title": "Kizazi cha Dhahabu",
        "writer": "Baraka Mwakyusa",
        "type": "series",
        "price": 4000,
        "free_episodes": 2,
        "published_days": 1,
        "cover": ("#4A2C15", "#E8B04B", "#FFF8E8"),
        "synopsis": (
            "Geita, 1998. Familia ya Mzee Nyerere inamiliki shamba dogo la mahindi — "
            "na chini yake, dhahabu ambayo haijulikani. Wageni wanafika na ofa ya "
            "milioni. Kizazi kimoja kinakubali, kingine kinakataa. Hadithi ya familia "
            "inayogawanyika kati ya utajiri wa haraka na heshima ya muda mrefu."
        ),
        "seasons": [
            (
                "Ardhi na Dhahabu",
                [
                    (
                        "Ardhi ya Baba",
                        P(
                            "Mzee Nyerere aliamini kwamba ardhi haitakiwi kuuzwa. Alikuwa akilima mahindi kwenye hekta mbili za ardhi yenye mawe, akijua kwamba kila msimu wa kiangazi ilikuwa mapambano. Watoto wake walicheka kimya walipoona wageni wakija na magari makubwa na kumpa ofa.",
                            "“Milioni hamsini,” mgeni alisema. “Kwa ardhi tu. Hatuwezi kuacha nyumba yako, lakini tutahitaji shamba lote.”",
                            "Nusu ya familia ilitaka kukubali. Nusu ikakataa. Mzee Nyerere hakusema kitu. Alichukua mkono wa mjukuu wake, Tumaini, na kumpeleka shambani.",
                            "“Unaona miti ile?” alisema. “Babu yako alipanda. Wewe utaipanda mingine. Ardhi inakumbuka mikono iliyoitunza. Dhahabu inakumbuka tu mikono iliyoichukua.”",
                        ),
                    ),
                    (
                        "Dhahabu ya Kwanza",
                        P(
                            "Kijana wa Nyerere, Deo, aliamua kuchimba usiku mmoja bila kumwambia baba yake. Alichukua jembe, tochi na ndugu wawili. Walichimba hadi asubuhi na kupata kitu kidogo kinachong'aa kwenye udongo mweusi: dhahabu, ndogo kama jicho la samaki.",
                            "Deo aliiweka kwenye kiganja chake. Alihisi uzito wake usio wa kawaida. “Hii ni mwanzo,” alisema.",
                            "Siku tatu baadaye, mgeni alirudi na mkataba. Deo alisaini bila kumwita baba yake. Alipewa milioni kumi mkononi, na ahadi ya asilimia kumi ya mapato yote. Alijenga nyumba ya matofali, akanunua gari, na kuwa mtu maarufu kijijini.",
                            "Mzee Nyerere hakugombana naye. Alimtazama tu na kusema, “Kila dhahabu ina kivuli chake. Umeuza ardhi, lakini bado hujauza kivuli.”",
                        ),
                    ),
                    (
                        "Wageni Kutoka Mjini",
                        P(
                            "Kampuni ilifika na mashine kubwa. Shamba la mahindi likawa shimo kubwa la rangi ya kahawia. Wanakijiji walipata kazi, lakini maji ya mto yaligeuka rangi. Watoto walianza kuugua. Nyerere aliketi nje ya nyumba yake kila jioni, akitazama mashine zikichimba.",
                            "Tumaini alikuwa na miaka kumi na tano. Alianza kuandika kila kitu kwenye daftari: tarehe, idadi ya malori, rangi ya maji, majina ya watoto waliokufa. Alimwomba babu yake kumpeleka kwa ofisi ya wilaya, lakini babu alisema, “Hakuna mtu atakayesikiliza. Lakini andika. Ukweli una nguvu zaidi ukiwa umeandikwa.”",
                            "Siku moja, mwanahabari kutoka Dar es Salaam alifika kijijini. Tumaini alimpa daftari lake. Mwanahabari alisoma kwa muda mrefu, kisha akamwuliza, “Una uhakika na hii?”",
                            "“Ndio,” Tumaini alisema. “Nina picha za kila siku.”",
                        ),
                    ),
                    (
                        "Bei ya Uaminifu",
                        P(
                            "Habari ilitoka kwenye gazeti. Kampuni ikakanusha. Deo alikasirika sana, akamwita Tumaini msaliti wa familia. Nyerere alikaa kimya hadi Deo alipomaliza kupiga kelele, kisha akasema, “Msaliti ni yule anayeuza kizazi chake kwa bei ndogo.”",
                            "Kampuni ilikubali kulipa fidia ndogo na kusafisha mto. Lakini shimo likabaki. Ardhi haikuwa tena ya kilimo. Deo alihamia mjini, akiacha familia yake. Miaka mitatu baadaye, alirudi akiwa mgonjwa, bila pesa.",
                            "Alimwomba msamaha baba yake. Nyerere alimkumbatia, kisha akampeleka shambani. “Tutaanza tena,” alisema. “Sio kwa dhahabu. Kwa mahindi.”",
                            "Walichimba kisima cha maji safi. Tumaini alianzisha shule ndogo ya kilimo hai. Kila msimu, wanafunzi walipanda miti kwenye ukingo wa shimo lililokuwa kimeo. Miti ilikua. Mizizi yake ilishika udongo.",
                        ),
                    ),
                    (
                        "Kizazi Kipya",
                        P(
                            "Miaka ishirini baadaye, Tumaini alikuwa mwalimu wa sayansi ya mazingira. Alirudi Geita na wanafunzi wake kufanya utafiti wa ardhi. Walikuta eneo la shimo limegeuka kuwa bwawa dogo la maji, likiwa na ndege na samaki wadogo.",
                            "Mmoja wa wanafunzi alimuuliza, “Kwa nini hatuchimbi dhahabu iliyobaki?”",
                            "Tumaini alitazama bwawa. “Kwa sababu dhahabu haitoshi. Tunahitaji maji, hewa na ardhi. Dhahabu inaweza kutununua, lakini haiwezi kuturudishia kile tulichokiuza.”",
                            "Alimtembelea Deo, ambaye alikuwa akifuga kuku nje ya kijiji. Deo alimpa daftari la zamani — lile lile la Tumaini — na kumwambia, “Nimekuwa nikilisoma kila siku. Nilijifunza kuhesabu hasara.”",
                            "Jioni hiyo, Tumaini aliketi chini ya mti alioupanda na babu yake. Nyota zilianza kuonekana. Alijua kwamba kizazi kipya hakiwezi kurithi dhahabu tu. Kinarithi uchaguzi: kuichukua, au kuiacha mahali pake.",
                        ),
                    ),
                ],
            )
        ],
    },
    {
        "title": "Barua kwa Mama",
        "writer": "Zawadi Mwenda",
        "type": "single",
        "price": 1000,
        "published_days": 19,
        "cover": ("#5A2A3A", "#F5C26B", "#FFF6F0"),
        "synopsis": (
            "Baada ya kifo cha mama yake, Neema anapata sanduku la barua ambazo mama "
            "alimwandikia kila siku lakini hakuzituma. Barua hizo zinaeleza maisha ya "
            "mama yake kwa uaminifu usio wa kawaida — ndoa, duka, ndoto, na siri "
            "moja ambayo Neema hakuwahi kujua. Hadithi fupi yenye barua nyingi na "
            "machozi machache."
        ),
        "seasons": [
            (
                "",
                [
                    (
                        "Barua kwa Mama",
                        P(
                            "Neema alipata sanduku la barua siku tatu baada ya mazishi. Lilikuwa chini ya kitanda cha mama yake, limefungwa kwa utepe wa shule ya msingi. Ndani yake kulikuwa na bahasha arobaini na saba, kila moja ikiwa na tarehe. Barua za kwanza zilikuwa za mwaka ambao Neema alizaliwa.",
                            "“Mama,” Neema alisema kwa sauti, akiwa peke yake chumbani. “Kwa nini hukunitumia hizi?”",
                            "Barua ya kwanza ilianza hivi: “Neema, leo nimekua. Nilikuwa na hofu kubwa. Dada yako alisema nitashindwa, lakini nilijua nitafanya kitu kikubwa. Sikuwahi kufikiria kikubwa ni nini. Labda ni wewe.”",
                            "Neema alisoma barua mbili kwa siku, si zaidi. Alihofia kuzimaliza. Kila barua ilikuwa na kitu kidogo: bei ya nyanya sokoni, ugomvi na baba yake, ndoto ya kufungua duka la vitabu, hofu ya kuzeeka. Mama yake hakuwa mtu mtulivu kama alivyodhani. Alikuwa mwanamke aliyependa kuchunguza mambo na kuogopa giza.",
                            "Barua ya arobaini na saba ilikuwa ya mwaka jana. Ilikuwa fupi: “Neema, kama unasoma hii, basi nimekwenda. Usinilie sana. Nilifanya makosa mengi, lakini sikuwahi kukosa kukupenda. Kitu kimoja tu: usiruhusu mtu yeyote akwambie ndoto zako ni kubwa mno. Mimi niliruhusu, na sasa ninakuomba msamaha.”",
                            "Neema alikunja barua na kuiweka kwenye bahasha yake. Kisha akafungua duka la vitabu dogo katikati ya mji, kwa pesa alizokuwa ameokoa kwa miaka mitatu. Aliliita “Barua.”",
                            "Siku ya ufunguzi, alimwandikia mama barua ya kwanza. Aliweka kwenye sanduku, akaifunga kwa utepe wa shule ya msingi. Alijua hakuna atakayeisoma, lakini alijua pia kwamba baadhi ya barua zinapaswa kuandikwa hata zisipofika.",
                        ),
                    ),
                ],
            )
        ],
    },
    {
        "title": "Safari ya Roho",
        "writer": "Emmanuel Kweka",
        "type": "parts",
        "price": 2000,
        "published_days": None,  # draft
        "cover": ("#1F3D2B", "#E9C46A", "#F4FBF4"),
        "synopsis": (
            "Draft. Mwalimu mstaafu anaanza safari ya kwenda kijijini kwao kwa miguu, "
            "akiamini kwamba kila hatua ni sehemu ya maombi. Hadithi ya sehemu nne "
            "kuhusu uzee, msamaha na kurudi nyumbani."
        ),
        "seasons": [
            (
                "",
                [
                    (
                        "Hatua ya Kwanza",
                        P(
                            "Mzee Kileo alifunga mlango wa nyumba yake ya mjini saa tatu asubuhi, akiwa na mkoba mmoja na fimbo ya mti. Alikuwa mwalimu mstaafu wa historia kwa miaka arobaini. Sasa alikuwa akirudi kijijini kwao kwa miguu, umbali wa kilomita themanini.",
                            "“Kwa nini hutumii basi?” mjukuu wake alimuuliza.",
                            "“Kwa sababu basi linakupitisha haraka kupita maisha yako,” alisema. “Mimi nataka kuyapitia polepole.”",
                        ),
                    ),
                    (
                        "Hatua ya Pili",
                        P(
                            "Siku ya pili alikutana na mkulima aliyekuwa akilima shamba la mpunga. Walikaa chini ya mti na kushirikiana chakula. Mkulima alimwuliza kuhusu mji. Mzee Kileo alimwuliza kuhusu mvua. Waligundua kwamba wote wawili walikuwa wakisubiri kitu kimoja: kurudi kwa kitu walichokuwa wamekipoteza.",
                        ),
                    ),
                    (
                        "Hatua ya Tatu",
                        P(
                            "Siku ya tatu alipata kijiji cha kwanza. Hakuna mtu aliyemkumbuka. Nyumba ya wazazi wake ilikuwa imebomoka. Aliketi juu ya jiwe na kutazama milima. Alijua sasa kwamba kurudi nyumbani si kufika mahali, ni kukubali kwamba mahali palibadilika.",
                        ),
                    ),
                    (
                        "Hatua ya Nne",
                        P(
                            "Siku ya nne alifika kwenye kanisa dogo la kijijini. Mchungaji alikuwa kijana mdogo, mwanafunzi wake wa zamani. Walisali pamoja. Baada ya ibada, Mzee Kileo alitangaza kwamba alikuwa akirudi kuishi kijijini. Wanakijiji walishangaa. “Lakini hakuna kitu hapa,” mmoja alisema.",
                            "“Ndio,” Mzee Kileo alijibu. “Ndio sababu nimerudi. Kuna kitu kinahitaji kujengwa.”",
                        ),
                    ),
                ],
            )
        ],
    },
]

DEMO_TEXTS = STORIES


def _create_story(spec):
    story = Story(
        slug=unique_slug(spec["title"]),
        title=spec["title"],
        writer=spec["writer"],
        synopsis=spec["synopsis"],
        type=spec["type"],
        price=spec["price"],
        free_episodes=spec.get("free_episodes", 2),
        status="published" if spec["published_days"] is not None else "draft",
        published_at=None,
    )
    if spec["published_days"] is not None:
        story.published_at = utcnow() - timedelta(days=spec["published_days"], hours=3)
    db.session.add(story)
    db.session.flush()

    bg, accent, ink = spec["cover"]
    filename = f"{story.slug}.jpg"
    make_cover(filename, story.title, story.writer, bg, accent, ink)
    story.cover = filename

    position = 1
    for season_index, (season_title, units) in enumerate(spec["seasons"], start=1):
        season = None
        if story.type == "series":
            season = Season(
                story_id=story.id,
                number=season_index,
                title=season_title,
                position=season_index,
            )
            db.session.add(season)
            db.session.flush()
        for number, (title, text) in enumerate(units, start=1):
            db.session.add(
                Unit(
                    story_id=story.id,
                    season_id=season.id if season else None,
                    number=number,
                    title=title,
                    text=text,
                    position=position,
                )
            )
            position += 1

    recompute_free_units(story)
    db.session.commit()
    return story


def _add_payment(phone, story, status, hours_ago, network="M-Pesa"):
    phone = normalize_phone(phone)
    when = utcnow() - timedelta(hours=hours_ago)
    payment = Payment(
        phone=phone,
        story_id=story.id,
        amount=story.price,
        network=network,
        order_reference=make_order_reference(),
        provider_tx_id="MOCK" + secrets.token_hex(4).upper(),
        status=status,
        created_at=when,
        paid_at=when if status == "successful" else None,
        message={
            "successful": "Malipo yamepokelewa.",
            "pending": "Inasubiri msomaji athibitishe kwenye simu yake.",
            "failed": "Mtandao umekataa malipo haya.",
        }.get(status, ""),
    )
    db.session.add(payment)
    db.session.flush()

    if status == "successful":
        db.session.add(
            Access(
                phone=phone,
                story_id=story.id,
                source="payment",
                payment_id=payment.id,
                granted_at=when,
            )
        )
    db.session.commit()
    return payment


def seed(reset: bool = False) -> None:
    from flask import current_app

    if reset:
        db.drop_all()
        db.create_all()
    else:
        db.create_all()

    make_icons()

    admin = Admin.query.filter_by(username="admin").first()
    if admin is None:
        password = os.environ.get("SEED_ADMIN_PASSWORD", "storika123")
        admin = Admin(username="admin")
        admin.set_password(password)
        db.session.add(admin)
        db.session.commit()
        print(f"Admin account: admin / {password}")

    if Story.query.count():
        print("Stories already exist — leaving the database untouched.")
        return

    stories = {spec["title"]: _create_story(spec) for spec in STORIES}

    # A small payment history so the admin dashboard is not empty.
    _add_payment(DEMO_PHONE, stories["Mzimu wa Bahari"], "successful", 30)
    _add_payment(DEMO_PHONE, stories["Nyota ya Mwezi"], "successful", 20)
    _add_payment("0755 111 222", stories["The Last Matatu"], "successful", 52)
    _add_payment("0688 900 100", stories["Barua kwa Mama"], "successful", 90, "Airtel Money")
    _add_payment("0788 456 321", stories["Kizazi cha Dhahabu"], "successful", 8, "Mixx by Yas")
    _add_payment("0754 777 888", stories["Kizazi cha Dhahabu"], "pending", 0.05, "HaloPesa")
    _add_payment("0713 222 333", stories["Mzimu wa Bahari"], "failed", 6)

    manual_phone = normalize_phone(DEMO_PHONE)
    db.session.add(
        Access(
            phone=manual_phone,
            story_id=stories["Kizazi cha Dhahabu"].id,
            source="admin",
            granted_by_id=admin.id,
            note="Alilipa kwa M-Pesa lakini taarifa ya uthibitisho ilichelewa.",
            granted_at=utcnow() - timedelta(days=1),
        )
    )
    db.session.add(
        AdminLog(
            admin_id=admin.id,
            action="grant_access",
            phone=manual_phone,
            story_id=stories["Kizazi cha Dhahabu"].id,
            note="Alilipa kwa M-Pesa lakini taarifa ya uthibitisho ilichelewa.",
        )
    )

    mzimu = stories["Mzimu wa Bahari"]
    units = mzimu.ordered_units
    db.session.add(
        ReadingProgress(
            phone=manual_phone,
            story_id=mzimu.id,
            unit_id=units[2].id,
            updated_at=utcnow() - timedelta(hours=2),
        )
    )
    nyota = stories["Nyota ya Mwezi"]
    db.session.add(
        ReadingProgress(
            phone=manual_phone,
            story_id=nyota.id,
            unit_id=nyota.ordered_units[1].id,
            updated_at=utcnow() - timedelta(hours=10),
        )
    )
    db.session.commit()

    print(f"Seeded {len(stories)} stories and demo payments.")
    print(f"Demo reader number: {DEMO_PHONE}")
    print("Admin login: admin / storika123")


def main():
    reset = "--reset" in sys.argv
    app = create_app()
    with app.app_context():
        seed(reset=reset)


if __name__ == "__main__":
    main()
