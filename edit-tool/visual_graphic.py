"""A small scene language for editorial illustrations. Art direction never becomes body copy."""
import re

from PIL import Image, ImageColor, ImageDraw, ImageOps

# The first term is the usual label. Alternatives also support a local recovery
# when a text model sends an old-style heading and paragraph instead of a scene.
TERMS = {
    "assistant": ("Grok Bot", "GrokBot", "Grockbot", "assistant", "robot", "agent", "bot"),
    "crm": ("CRM", "sales pipeline", "contacts", "customer relationship management"),
    "database": ("Database", "records table", "database table", "SQL", "database records"),
    "calendar": ("Calendar", "appointment", "schedule", "booking"),
    "email": ("Email", "inbox", "mail", "email message"),
    "document": ("Document", "report", "file", "PDF"),
    "chat": ("Chat", "message", "conversation", "prompt"),
    "browser": ("Browser", "website", "webpage", "dashboard", "screen"),
}
SCHEMA = ('{"layout":"illustration","composition":"single|hub|flow|compare","theme":"light|dark",'
          '"elements":[{"kind":"assistant|crm|database|calendar|email|document|chat|browser",'
          '"label":"optional subject name"}],"secure":false,"accent":"#38ceb8","icon":"offered ID or none"}')
DIRECTION = ("Return drawable objects and their relationship. The first element is the subject. "
             "Use hub to connect it to two systems. CRM draws contacts and pipeline columns. Database draws rows "
             "and columns. Set secure=true only for a lock mentioned in the input. A chat/prompt card is a "
             "visual frame. Never paste the brief, a headline, body copy or stage directions into it. "
             "Each label is optional and may contain at most three words naming an actual entity in the input. "
             "Example: a bot connecting a CRM and secure database uses assistant, crm and database in that order.")


def words(text):
    return re.findall(r"[\w]+(?:[-’'][\w]+)*", text, flags=re.UNICODE)


def contains(text, term):
    return re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", text, re.I)


def clean_label(label, source):
    if not isinstance(label, str):
        return ""
    label = " ".join(words(label))
    if not 1 <= len(label.split()) <= 3 or len(label) > 26:
        return ""
    if re.search(r"\b(?:show|draw|place|create|extend[s]?|left|right|design|featuring|highlights|render|illustrate|sleek|futuristic|seamless|one arm|the other)\b", label, re.I):
        return ""
    return label if contains(" ".join(words(source)), label) else ""


def matched(source):
    found = []
    for kind, terms in TERMS.items():
        for term in terms:
            hit = contains(source, term)
            if hit:
                label = term if term in ("CRM", "SQL", "PDF", "Grok Bot", "Database", "Calendar", "Document", "Browser", "Chat", "Email") else hit.group()
                found.append((hit.start(), kind, label))
                break
    # "chat/prompt card" often describes the container, not the subject.
    specific = [hit for hit in found if hit[1] not in ("chat", "browser")]
    if specific:
        found = [hit for hit in found if hit in specific or not re.search(
            r"(?:chat[/ ](?:prompt|card)|prompt card|browser frame)", source, re.I)]
    found.sort(key=lambda hit: (hit[1] != "assistant", hit[0]))
    return {kind: label for _, kind, label in found}


def scene(raw, brief, speech, *, only_spoken=False):
    """Compile a new provider response. Unsupported prose is discarded, never drawn."""
    if not isinstance(raw, dict):
        raise ValueError("The design model needs to return a graphic object.")
    source = speech if only_spoken else " ".join([brief, speech])
    known = matched(brief) or matched(speech)
    elements = []
    proposed = raw.get("elements")
    if raw.get("layout") == "illustration" and isinstance(proposed, list):
        for item in proposed[:3]:
            if not isinstance(item, dict) or item.get("kind") not in TERMS:
                continue
            kind = item["kind"]
            elements.append({"kind": kind, "label": clean_label(item.get("label"), source)
                             or clean_label(known.get(kind), source)})
    # A literal "chat card" response from some models omits the actual integrations.
    linked = {"assistant", "crm", "database"}
    if not elements or (linked.issubset(known) and not linked.issubset(e["kind"] for e in elements)):
        elements = [{"kind": k, "label": clean_label(v, source)} for k, v in list(known.items())[:3]]
        if linked.issubset(known):
            elements = [{"kind": k, "label": clean_label(known[k], source)} for k in ("assistant", "crm", "database")]
    if not elements:
        raise ValueError("The design model supplied no drawable subject. Name an object in the brief and request a new design.")
    if linked == {e["kind"] for e in elements}:
        elements.sort(key=lambda e: ("assistant", "crm", "database").index(e["kind"]))
    comp = raw.get("composition")
    if len(elements) == 1:
        comp = "single"
    elif comp not in ("hub", "flow", "compare") or comp == "hub" and len(elements) < 3:
        comp = "hub" if len(elements) == 3 and elements[0]["kind"] == "assistant" else "flow"
    if linked == {e["kind"] for e in elements} and re.search(r"\b(arm|connect\w*|integration)\b",source,re.I):
        comp = "hub"
    theme = raw.get("theme")
    if theme not in ("light", "dark"):
        theme = "dark" if re.search(r"\b(futuristic|dark|night)\b", brief, re.I) else "light"
    accent = raw.get("accent")
    return {"layout":"illustration", "composition":comp, "elements":elements, "theme":theme,
            "secure":bool(re.search(r"\b(secure|secured|locked|encrypted|private|lock)\b", source, re.I)),
            "accent":accent if isinstance(accent,str) and re.fullmatch(r"#[\da-fA-F]{6}", accent) else "#39cabb"}


def checked(spec):
    elements = spec.get("elements")
    if (not isinstance(elements, list) or not 1 <= len(elements) <= 3
            or spec.get("composition") not in ("single", "hub", "flow", "compare")
            or spec.get("theme", "light") not in ("dark", "light")):
        raise ValueError("Reopen the graphic and request a new design.")
    for item in elements:
        if (not isinstance(item, dict) or item.get("kind") not in TERMS or not isinstance(item.get("label"), str)
                or len(item["label"]) > 26 or len(words(item["label"])) > 3):
            raise ValueError("Choose a supported visual with a short subject label.")
    return {"layout":"illustration", "composition":spec["composition"], "theme":spec.get("theme","light"),
            "elements":elements, "accent":spec.get("accent","#39cabb"), "secure":spec.get("secure") is True}


def blend(a,b,mix):
    return tuple(round(x*(1-mix)+y*mix) for x,y in zip(ImageColor.getrgb(a), ImageColor.getrgb(b)))


def render(spec, size, icon, font, typeface, picture, labels=True):
    """Draw geometric artwork at a stable working size, including at thumbnail resolution."""
    w,h=size
    aspect=min(2.4,max(.72,w/h))
    W,H=round(800*aspect),800
    dark=spec["theme"]=="dark"
    back, surface, raised, ink, muted = (("#101c2b","#203447","#2b4257","#eef7fc","#69849b") if dark
                                         else ("#eef3f6","#ffffff","#e6edf2","#142e40","#96aabb"))
    accent=blend(spec["accent"],"#54d9cb" if dark else "#177c82",.35)
    edge=blend(surface,muted,.45)
    im=Image.new("RGB",(W,H),back)
    d=ImageDraw.Draw(im)
    for y in range(H):
        mix=.16*(1-y/H)
        d.line((0,y,W,y),fill=blend(back,"#568ba0",mix))
    # A deliberately quiet drafting grid around the illustration.
    for y in range(18,H,34):
        for x in range(18,W,34):
            d.ellipse((x,y,x+2,y+2),fill=blend(back,muted,.21))
    elements=spec["elements"]
    count=len(elements)
    comp=spec["composition"]
    if count==1:
        poses=[(.5,.46,min(W*.56,H*.55))]
    elif comp=="hub" and count==3:
        if aspect>=1.65:
            width=min(W*.276,H*.55)
            poses=[(.5,.43,width),(.168,.55,width),(.832,.55,width)]
        else:
            width=min(W*.40,H*.43)
            poses=[(.50,.245,width),(.25,.67,width),(.75,.67,width)]
    elif count==3 and aspect<1.3:
        width=min(W*.40,H*.40)
        poses=[(.25,.29,width),(.75,.29,width),(.5,.72,width)]
    else:
        width=min(W/count*.85,H*.63)
        poses=[((i+.5)/count,.48,width) for i in range(count)]
    positions=[(round(x*W),round(y*H),s) for x,y,s in poses]
    def line(points, fill, width):
        d.line(points,fill=fill,width=max(1,round(width)),joint="curve")
    if comp!="compare":
        pairs=[(0,j) for j in range(1,count)] if comp=="hub" else [(j,j+1) for j in range(count-1)]
        for first,second in pairs:
            x,y,s=positions[first];xx,yy,z=positions[second]
            sign=1 if xx>=x else -1
            # Articulated traces reach the side of each device. Glyphs cover their inner ends.
            if comp=="hub" and elements[first]["kind"]=="assistant":
                wrist=x+sign*s*.50
                if abs(yy-y)>abs(xx-x)*.55:
                    p=[(wrist,y),(wrist,y+(yy-y)*.18),(xx,y+(yy-y)*.58),(xx,yy)]
                else:
                    p=[(wrist,y),(wrist+(xx-wrist)*.25,y),(wrist+(xx-wrist)*.65,yy),(xx,yy)]
            else:
                p=[(x,y),(x+(xx-x)*.40,y),(x+(xx-x)*.63,yy),(xx,yy)]
            line(p,blend(back,muted,.65),max(7,s*.035));line(p,accent,max(2,s*.013))
            for px,py in p[1:3]:
                r=max(3,s*.023)
                d.ellipse((px-r,py-r,px+r,py+r),fill=surface,outline=accent,width=max(2,round(r*.48)))
    for i,(node,(cx,cy,span)) in enumerate(zip(elements,positions)):
        # Primitives live in a 100 by 76 local coordinate system, centred on the device.
        u=span/100
        def pt(x,y):return (round(cx+(x-50)*u),round(cy+(y-38)*u))
        def box(x,y,r,b):return (*pt(x,y),*pt(r,b))
        def rect(x,y,r,b,rad,fill,stroke=None,weight=1):
            d.rounded_rectangle(box(x,y,r,b),radius=max(0,round(rad*u)),fill=fill,outline=stroke,width=max(1,round(weight*u)))
        def disk(x,y,rx,ry,fill,stroke=None):
            d.ellipse(box(x-rx,y-ry,x+rx,y+ry),fill=fill,outline=stroke,width=max(1,round(u)))
        def path(coords,col,weight=2):line([pt(*p) for p in coords],col,u*weight)
        kind=node["kind"]
        if kind=="assistant":
            # Mask, optical visor, shoulders and two jointed arms form a bot even without a logo.
            for sign in (-1,1):
                arm=[(50+sign*19,52),(50+sign*33,49),(50+sign*43,38),(50+sign*50,38)]
                path(arm,muted,5);path(arm,accent,1.2)
                for a,b in arm[1:3]:disk(a,b,2.9,2.9,surface,accent)
            rect(27,47,73,73,9,raised,edge);rect(32,52,68,68,5,surface)
            rect(23,10,77,48,11,raised,edge,1.3);rect(28,15,72,42,8,back,muted)
            for x in (40,60):rect(x-4,24,x+4,29,2,accent)
            path([(43,35),(47,37),(53,37),(57,35)],muted,1.4)
            path([(50,10),(50,5),(56,3)],muted,2);disk(57,3,2,2,accent)
            if not icon or i:rect(42,59,58,61,1,accent)
        else:
            rect(1,5,99,73,7,blend(back,"#000000",.23))
            rect(0,2,100,69,7,surface,edge,1.2)
            rect(6,8,94,16,3,raised)
            for j in range(3):disk(11+j*4,12,1,1,accent if j==0 else muted)
            if kind=="crm":
                rect(6,21,35,62,3,raised)
                for j in range(3):
                    y=28+j*13;disk(13,y-1,2.4,2.4,muted);rect(9,y+2,17,y+5,1.5,muted)
                    rect(20,y,31,y+1.8,1,muted)
                for j,n in enumerate((2,3,1)):
                    x=40+j*18;rect(x,21,x+14,24,1,accent)
                    for k in range(n):rect(x,28+k*10,x+14,35+k*10,1.6,raised,edge,.6)
            elif kind=="database":
                rect(7,22,93,62,2,raised)
                rect(8,23,92,29,1,accent)
                for j in range(3):
                    y=33+j*10
                    for x,length in ((12,12),(34,20),(66,13)):
                        rect(x,y,x+length,y+2,1,muted)
                    path([(8,y+5),(92,y+5)],edge,.8)
                for x in (29,60):path([(x,29),(x,61)],edge,.8)
                if spec["secure"]:
                    disk(86,59,11,11,surface,accent)
                    d.arc(box(82,52,90,61),180,360,fill=accent,width=max(2,round(1.6*u)))
                    rect(80.8,57,91.2,64,1.5,accent)
            elif kind=="calendar":
                for r in range(3):
                    for c in range(5):
                        x=10+c*17;y=22+r*13
                        rect(x,y,x+12,y+9,2,accent if (r,c)==(1,2) else raised)
            elif kind=="email":
                rect(21,23,79,58,4,raised,muted,1.4)
                path([(22,25),(50,44),(78,25)],accent)
            elif kind=="chat":
                rect(9,23,70,38,6,raised);rect(36,44,90,58,6,accent)
                for x in (24,34,44):disk(x,31,1.8,1.8,muted)
            elif kind=="document":
                rect(28,20,71,64,2,raised,edge)
                for j,l in enumerate((21,29,25,16)):rect(34,28+j*8,34+l,30+j*8,1,accent if not j else muted)
            else:
                rect(7,22,28,62,2,raised);rect(33,22,92,42,3,raised)
                for j in range(3):rect(34+j*20,47,50+j*20,61,2,accent if not j else raised)
        if i==0 and icon:
            # Use the supplied product image itself, including transparent pixels.
            side=max(8,round(span*(.23 if kind=="assistant" else .21)))
            symbol=picture(icon,side,spec["accent"])
            x,y=pt(50,60) if kind=="assistant" else pt(84,12)
            im.paste(symbol,(x-symbol.width//2,y-symbol.height//2),symbol)
        if labels and node["label"]:
            caption=node["label"]
            maxw=min(span*1.07,W*.87)
            fs=min(54,max(18,round(span*.115)))
            face=typeface(fs,True,font)
            while fs>8 and d.textlength(caption,font=face)>maxw:
                fs-=1;face=typeface(fs,True,font)
            x,y=pt(50,81)
            d.text((x,y),caption,font=face,fill=ink,anchor="mt")
    # Extreme selections get symmetric padding instead of distorted controls.
    return ImageOps.pad(im,size,method=Image.Resampling.LANCZOS,color=back)
