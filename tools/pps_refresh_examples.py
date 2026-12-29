"""Synthetic controller annotations for historical RDOs already in project fixtures.

Never serializes or exports packets. The fixture clock, labels and message
numbers are test metadata only. All stored request objects remain unmodified.
"""
if __package__:
    from . import pps_refresh as audit
else:
    import pps_refresh as audit


def example_record():
    anchor=audit.parse_json(audit.read_bytes(audit.session.FIX/"synthetic.json"))
    cap=anchor["capture"]
    cap["events"]=cap["events"][:11]
    last=cap["events"][-1]
    exchange=cap["events"][-2]
    reference=audit.session.charge_paths.load_matrix()
    evidence=audit.session.sop.from_hex(exchange["sop_hex"],5000,True,exchange["pdp_mw"])
    audit.need(tuple(int(w,16) for w in reference["source_words"])==evidence["source_words"],
               "fixture_source")
    saved={(row["protocol"],row["mv"],row["ma"]):row["request_word"] for row in reference["profiles"]}
    audit.need(int(saved[("pps",20000,3250)],16)==evidence["request_word"],"fixture_previous")
    doc={**audit.HEADER,"kind":"synthetic","anchor":anchor,"uncertainty_ns":1000,
         "continuous":True,"source_ready_rx_eop_ns":exchange["end_ns"]+100000,"events":[]}
    events=doc["events"]
    common={"capture_id":cap["capture_id"],"stream":cap["stream"],
            "anchor_sha256":audit.pd.energy_digest(anchor)}
    def note(timestamp,i,op,**fields):
        events.append({**common,"op":op,"sequence":last["sequence"]+len(events)+1,
                       "attempt":i,"at_ns":timestamp,**fields})
    # Attempts are fabricated log annotations. The objects are references to
    # previously recorded simulated values, not newly computed requests.
    cases=[
        (("pps",20000,3250),5,0,3,9,True),
        (("pps",20000,3000),6,2,12,8,False),
        (("pps",12000,3000),7,3,4,7,False),
        (("pps",20000,3000),0,4,3,9,False),
        (("pd_fixed",20000,3000),1,6,3,8,False),
    ]
    now=exchange["end_ns"]
    present=("pps",20000,3250)
    for i,(candidate,sink_seq,src_seq,reply,seconds,repeated) in enumerate(cases,1):
        at=now+seconds*audit.SECOND
        start=len(events)
        details={"frame":"SOP","revision":2,"power_role":"sink","data_role":0,
                 "message_id":sink_seq,"type_code":2,"objects":[saved[candidate]]}
        note(at,i,"packet",**details)
        if repeated:
            note(at+50000,i,"packet",**details)
        incoming={"frame":"SOP","revision":2,"power_role":"source","data_role":1,"objects":[]}
        now=at+1_000_000
        note(now,i,"packet",**incoming,message_id=src_seq,type_code=reply)
        if reply==3:
            now+=4_000_000
            note(now,i,"packet",**incoming,message_id=src_seq+1,type_code=6)
            present=candidate
        note(now+500000,i,"status",protocol=present[0],mv=present[1],ma=present[2],
             source_ready_rx_eop_ns=now+100000 if present[0]=="pps" else None,
             vbus_present=True,receipt_sha256=audit.receipt(events[start:]))
    note(now+1_000_000,i,"detach")
    return doc
