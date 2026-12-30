#!/usr/bin/env python3
import sys, traceback, os

# Ejecutar el script con manejo de errores explícito
def main():
    """
    update_dashboard.py — Dashboard McKinsey-Jamar v2.0
    Flujo completo en cada ejecución (cada 10 min):
      1. SYNC ESTRUCTURAL: sincroniza summary, frente, subfrente, status, owner, pais, sw
      2. ESTADOS: recalcula done/prog/todo (Opcion B)
      3. LISTAS: reconstruye LATE, WEEK, PROXIMAS+SINFECHA
    """
    import os, re, json, base64, urllib.request, urllib.error
    from concurrent.futures import ThreadPoolExecutor
    import faulthandler, time as _time
    _T0=_time.time()
    faulthandler.dump_traceback_later(180, repeat=True)  # diagnostico: cada 3 min imprime en que linea esta el script
    from collections import defaultdict
    from datetime import date, datetime, timedelta
    
    JIRA_BASE  = "https://hubdigitaljamar.atlassian.net"
    JIRA_EMAIL = os.environ["JIRA_EMAIL"]
    JIRA_TOKEN = os.environ["JIRA_TOKEN"]
    GH_PAT     = os.environ["GH_PAT"]
    GH_REPO    = "mckinsey-jamar/dashboard-mckinsey-jamar"
    TODAY      = date.today().isoformat()
    WEEK_END   = (date.today() + timedelta(days=7)).isoformat()
    
    # Nombres a mostrar que difieren de Jira (vacio por ahora)
    SUMMARY_OVERRIDE = {}
    # Iniciativas que Mela quiere ver aunque la API de Jira no las devuelva (MO-45 da 404 por API).
    # Se mantienen con los datos que ya estan en DATA (no se sincronizan) y no se les borra el frente.
    STATIC_VISIBLE = set()
    # SW_TO_MO: mapeo definitivo + detectado dinámicamente
    SW_TO_MO = {
        # S&OP
        "SOE":"MO-1","DEP":"MO-2","MSOP":"MO-3","MEJ":"MO-4","PROVED":"MO-5",
        # Inventarios
        "ECI":"MO-7","DEIT":"MO-8","DEF":"MO-9","SLOBM":"MO-10",
        "JCTR":"MO-65","SLOBDECO":"MO-66","SLOBDECPA":"MO-67",
        # Almacenamiento
        "PTMZR":"MO-11","EMPA":"MO-13","LEANW":"MO-30","SB3D":"MO-31",
        "LEANWPA":"MO-69",
        # Transporte
        "IMPCSE":"MO-28","MIOT":"MO-26","FCCDA":"MO-34","OPR":"MO-76","MXAT":"MO-77",
        # Post-venta
        "ZT5F":"MO-33","WF5":"MO-35","SDR":"MO-36","PDSP":"MO-37","IM":"MO-40","OP":"MO-41",
        # FOE
        "TLGDL":"MO-44","EEMOC":"MO-45","SF":"MO-46","EODV":"MO-47",
        # Post-venta adicional
        "ISMC":"MO-55",
        # Crédito — Cartera y Cobranza (planes sin vinculo Polaris en Jira; asociados por nombre, confirmado por Mela)
        "FESLPDP":"MO-105","RYODGC":"MO-104",
        # Crédito — Cartera y Cobranza (planes sin vinculo Polaris en Jira; asociados por nombre, confirmado por Mela)
        # Crédito — E2E
        "IEPRFEEFDC":"MO-54","ICD":"MO-56",
        # Crédito — Modelo Riesgos
        "CODCEYBM":"MO-50","MDCB":"MO-52",
        # Crédito — Curva de Valor
        "IPDPCDAR":"MO-58","IPDPCDBR":"MO-59","PROP":"MO-88","RF1D":"MO-89",
        # Otros
        "MDOOMC":"MO-49","EDP":"MO-53",
        "RCD3":"MO-27",  # 4C. Mejorar entrega en primer intento (Transporte)
    }

    # Iniciativas excluidas del dashboard: frente/subfrente en blanco en Jira PD
    # El índice JQL puede estar desactualizado — actualizar si cambia en Jira
    EXCLUDED_MO = {
        "MO-45",  # 4B duplicada (Evolucion modelo operativo CNP): no existe en Jira; vigente = MO-98
        "MO-24",  # 4A sin frente/subfrente en Jira PD
    "MO-60",  # 1AP sin frente/subfrente en Jira
        "MO-61",  # 1EP sin frente en Jira
    "MO-62",  # 1EP sin frente/subfrente en Jira
    "MO-71",  # 3CP sin frente/subfrente en Jira PD
        # Nuevas exclusiones (sin frente/subfrente en Jira PD):
    "MO-8",  # 2D sin frente/subfrente
    "MO-9",  # 2B sin frente/subfrente
    "MO-12",  # 3B sin frente/subfrente
    "MO-32",  # 3C sin frente/subfrente
    "MO-70",  # 3BP sin frente/subfrente
    "MO-72",  # 3GP sin frente/subfrente
    "MO-94",  # 2D sin frente (solo subfrente)
    "MO-63",  # 2AP no se está trabajando actualmente (confirmado por Mela)
    "MO-68",  # 2DP no se está trabajando actualmente (confirmado por Mela)
    "MO-64",  # 2BP archivada en Jira (confirmado por Mela) — no mostrar
}
    MO_TO_SW = {v:k for k,v in SW_TO_MO.items()}
    
    # KNOWN_TOTALS: se actualiza dinámicamente si not_done > total
    KNOWN_TOTALS = {
        "SOE":99,"DEP":139,"MSOP":29,"MEJ":37,"PROVED":37,"ECI":28,"DEIT":111,
        "SLOBM":14,"JCTR":58,"SLOBDECO":55,"SLOBDECPA":22,"RCD3":43,"IMPCSE":24,
        "MIOT":1,"OPR":20,"ZT5F":13,"FCCDA":38,"WF5":28,"SDR":29,"PDSP":96,
        "IM":28,"OP":48,"TLGDL":12,"EEMOC":10,"SF":47,"EODV":42,"ISMC":3,
        "IEPRFEEFDC":70,"ICD":34,"CODCEYBM":9,"IPDPCDAR":50,"IPDPCDBR":54,
        "PTMZR":12,"RF1D":9,"PROP":22,"MDCB":9,
        "LEANW":0,"LEANWPA":0,"MXAT":0,"MDOOMC":0,"EDP":0,"FESLPDP":0,"RYODGC":0,
    }
    # Normalizar nombres de frente/subfrente que llegan de Jira
    # para que coincidan con los nombres en SF_ORDER del dashboard
    SF_NORMALIZE = {
        # Subfrentes sin tilde → con tilde (nombre canónico)
        'Curva de Valor de Credito': 'Curva de Valor Crédito',
        'Curva de Valor Credito':    'Curva de Valor Crédito',
        'E2E proceso de Credito':    'E2E proceso de Crédito',
        'E2E Proceso de Credito':    'E2E proceso de Crédito',
        'Post-Venta':                'Post-venta',
        'Almacen':                   'Almacenamiento',
    }
    def norm_sf(v): return SF_NORMALIZE.get(v, v)
    def norm_fr(v): return v  # frente generalmente viene bien

    def l3_date(v):
        """customfield_11091 ahora es 'Fecha L3' (rango de fechas serializado). Devuelve 'YYYY-MM-DD' o ''."""
        if not v: return ""
        try:
            if isinstance(v,str): v=json.loads(v)
            if isinstance(v,dict): v=v.get("start") or v.get("end") or ""
        except Exception:
            pass
        v=str(v or "")
        return v[:10] if re.match(r"^\d{4}-\d{2}-\d{2}",v) else ""

    def num(v, ctx=""):
        """Convierte valores de campos numericos de Jira a int sin romper la sincronizacion
        (un campo puede traer texto/JSON, p.ej. un rango de fechas, si alguien lo edita mal)."""
        if v is None or v == "": return 0
        if isinstance(v,(int,float)): return int(v)
        try: return int(float(str(v).replace(",","").strip()))
        except Exception:
            print("  AVISO: valor no numerico ignorado"+((" en "+ctx) if ctx else "")+": "+str(v)[:60])
            return 0


    
    # ── Helpers Jira ───────────────────────────────────────────────────────────────
    def jira_auth():
        cred = base64.b64encode((JIRA_EMAIL+":"+JIRA_TOKEN).encode()).decode()
        return {"Authorization":"Basic "+cred,
                "Accept":"application/json","Content-Type":"application/json"}
    
    def jira_post(jql, fields=None, max_results=100):
        body = {"jql":jql,"maxResults":max_results}
        if fields: body["fields"] = fields if isinstance(fields,list) else [fields]
        req = urllib.request.Request(
            JIRA_BASE+"/rest/api/3/search/jql",
            data=json.dumps(body).encode(), headers=jira_auth(), method="POST")
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                return json.loads(r.read()).get("issues",[])
        except Exception as ex:
            print("  JIRA ERR: "+str(ex)[:80]+" | "+jql[:60]); return []
    
    def jira_get(key, fields):
        """GET individual de un issue — obtiene campos que el batch no devuelve"""
        url=(JIRA_BASE+"/rest/api/3/issue/"+key
             +"?fields="+",".join(fields))
        req=urllib.request.Request(url,headers=jira_auth())
        try:
            with urllib.request.urlopen(req,timeout=15) as r:
                return json.loads(r.read()).get("fields",{})
        except Exception as ex:
            print("  jira_get err "+key+": "+str(ex)[:50]); return {}

    def jira_all(jql, fields=None, per_page=100, max_pages=8):
        all_issues=[]; next_token=None
        for page in range(max_pages):
            body={"jql":jql,"maxResults":per_page}
            if fields: body["fields"]=fields if isinstance(fields,list) else [fields]
            if next_token: body["nextPageToken"]=next_token
            req=urllib.request.Request(
                JIRA_BASE+"/rest/api/3/search/jql",
                data=json.dumps(body).encode(),headers=jira_auth(),method="POST")
            try:
                with urllib.request.urlopen(req,timeout=25) as r:
                    data=json.loads(r.read())
            except Exception as ex:
                print("  PAGE ERR p"+str(page)+": "+str(ex)[:60]); break
            issues=data.get("issues",[])
            all_issues.extend(issues)
            if data.get("isLast",True) or not issues: break
            next_token=data.get("nextPageToken")
            if not next_token: break
        return all_issues
    
    # ── Helpers GitHub ─────────────────────────────────────────────────────────────
    def gh_headers():
        return {"Authorization":"token "+GH_PAT,
                "Accept":"application/vnd.github.v3+json","Content-Type":"application/json"}
    
    def gh_get(path):
        req=urllib.request.Request(
            "https://api.github.com/repos/"+GH_REPO+"/contents/"+path,
            headers=gh_headers())
        with urllib.request.urlopen(req) as r:
            d=json.loads(r.read())
        return base64.b64decode(d["content"]).decode("utf-8"),d["sha"]
    
    def gh_put(path,content,sha,message):
        data=json.dumps({"message":message,
            "content":base64.b64encode(content.encode()).decode(),
            "sha":sha,"branch":"main"}).encode()
        req=urllib.request.Request(
            "https://api.github.com/repos/"+GH_REPO+"/contents/"+path,
            data=data,headers=gh_headers(),method="PUT")
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())
    
    # ── Helpers generales ─────────────────────────────────────────────────────────
    def clean(s):
        return (s or "").strip().replace('"','\\"').replace("'","\\'")
    
    def get_pais(fv):
        if not fv: return ""
        vals=fv if isinstance(fv,list) else [fv]
        vals=[v.get("value","") if isinstance(v,dict) else str(v) for v in vals]
        col=any("olombia" in v or v=="COL" for v in vals)
        pan=any("anam" in v or v=="PAN" for v in vals)
        return "Global" if col and pan else "PAN" if pan else "COL" if col else ""
    
    def replace_var(html,name,new_content):
        s=html.find("var "+name+" = {")
        if s==-1: return html
        depth=0; pos=s+len("var "+name+" = ")
        while pos<len(html):
            if html[pos]=="{": depth+=1
            elif html[pos]=="}":
                depth-=1
                if depth==0: return html[:s]+new_content+html[pos+1:]
            pos+=1
        return html
    def count_by_proj(issues):
        total=defaultdict(int); prog=defaultdict(int)
        for iss in issues:
            if "fields" not in iss: continue
            proj=iss["fields"].get("project",{}).get("key","")
            if not proj: continue
            cat=iss["fields"].get("status",{}).get("statusCategory",{}).get("key","")
            total[proj]+=1
            if cat=="indeterminate": prog[proj]+=1
        return total,prog
    
    def fmt_task(t):
        key=str(t.get('key') or '')
        summary=str(t.get('summary') or '')
        due=str(t.get('due') or '')
        assignee=str(t.get('assignee') or 'Sin asignar')
        status=str(t.get('status') or '')
        ps=str(t.get('ps') or '')
        es=str(t.get('es') or '')
        return ('{key:"'+key+'",summary:"'+summary+'",'
                'duedate:"'+due+'",assignee:"'+assignee+'",'
                'status:"'+status+'",ps:"'+ps+'",es:"'+es+'" }')

    def build_var(name,by_mo,comment):
        lines=["var "+name+" = {","  // "+TODAY+" \u2014 "+comment]
        for mo_key in sorted(MO_TO_SW.keys(),key=lambda x:int(x.split("-")[1])):
            tasks=by_mo.get(mo_key,[])
            if not tasks: continue
            lines.append("  '"+mo_key+"': [")
            for j,t in enumerate(tasks):
                lines.append(fmt_task(t)+("," if j<len(tasks)-1 else ""))
            lines.append("  ],")
        lines.append("};")
        return "\n".join(lines)
    
    # ══════════════════════════════════════════════════════════════════════════════
    print("="*60)
    print("Actualizacion v2.0 — "+TODAY)
    print("="*60)
    
    # ── PASO 1: SYNC ESTRUCTURAL ──────────────────────────────────────────────────
    print("\n[1/3] SYNC ESTRUCTURAL — MO issues con todos los campos...")
    
    mo_issues = jira_all(
        "project = MO ORDER BY key ASC",
        ["summary","status","customfield_11022","customfield_11055",
         "customfield_11057","customfield_11197","customfield_11264","issuelinks"], 100, 5)
    
    print("  Issues MO: "+str(len(mo_issues)))
    
    # Construir mapa de datos desde Jira
    jira_data = {}
    for i in mo_issues:
        key = i["key"]
        f   = i["fields"]
    
        # Frente (customfield_11022)
        fr_list = f.get("customfield_11022") or []
        frente  = fr_list[0].get("value","") if fr_list else ""
    
        # Subfrente (customfield_11055)
        sf_list   = f.get("customfield_11055") or []
        subfrente = norm_sf(sf_list[0].get("value","") if sf_list else "")
        # Regla: solo procesar iniciativas con Frente Y Subfrente asignados
        # También excluir si está en EXCLUDED_MO (índice Jira puede estar desactualizado)
        if key in EXCLUDED_MO:
            continue
        # Inferir frente si está vacío pero el subfrente lo indica
        if not frente and subfrente in ('S&OP','Inventarios','Almacenamiento','Transporte','Post-venta','Compras'):
            frente='Operaciones'
        elif not frente and subfrente in ('FOE','E2E proceso de Credito','Curva de Valor de Credito','Modelo de Riesgos','Cartera y Cobranza'):
            frente='Crédito'
        if not frente or not subfrente:
            continue  # excluir del dashboard completamente
    
        # Status
        st = f["status"]["name"].split(":")[0].strip()
    
        # Owner (customfield_11057)
        ow_list = f.get("customfield_11057") or []
        owner   = ow_list[0].get("value","Sin asignar") if ow_list else "Sin asignar"
    
        # Pais (customfield_11197)
        pais = get_pais(f.get("customfield_11197"))

        # Categoria (customfield_11264) — Caso de Negocio / Habilitadora / MVP
        cat_list = f.get("customfield_11264") or []
        cat = cat_list[0].get("value","") if cat_list else ""
    
        # Summary
        summary = f.get("summary","")
    
        # SW desde issuelinks (Polaris work item link)
        sw = ""
        for link in f.get("issuelinks",[]):
            if link.get("type",{}).get("name") == "Polaris work item link":
                inward = link.get("inwardIssue",{})
                if inward and "key" in inward:
                    sw = inward["key"].split("-")[0]; break
    
        # Si encontró sw nuevo no mapeado, agregarlo
        if sw and sw not in SW_TO_MO:
            SW_TO_MO[sw] = key
            MO_TO_SW[key] = sw
            if sw not in KNOWN_TOTALS: KNOWN_TOTALS[sw] = 0
            print("  NUEVO SW detectado: "+sw+" → "+key)
    
        jira_data[key] = {
            "frente":frente,"subfrente":subfrente,"summary":clean(SUMMARY_OVERRIDE.get(key,summary)),
            "rec": num(f.get("customfield_11094"), key+" 11094"),  # KPI impacto en USD (customfield_11094) — NO convertir a COP
            "ot":  0,  # customfield_11091 ahora es "Fecha L3" (fecha), ya no es OT numérico
            "l3":  l3_date(f.get("customfield_11091")),
            "ct": 0,
            "status":st,"owner":clean(owner),"pais":pais,"sw":sw,"cat":clean(cat)
        }
    
    print("  Frentes detectados: "+str(set(v["frente"] for v in jira_data.values() if v["frente"])))

    # ── PASO 2: Sincronizar KPI impacto (REC/OT) con query individual por issue ──
    # ── SYNC REC/OT: consulta en CADA ciclo, sin caché, directo de Jira PD ─────
    # Usa JQL 'customfield_11094 > 0' que funciona correctamente con el token
    # Esto garantiza que cada cambio en KPI impacto se refleja en el siguiente ciclo
    # ── PASO 2: Sincronizar REC/OT usando jira_get individual (no batch API) ──────
    # RAZÓN: el batch search API devuelve customfield_11094 escalado diferente
    # para iniciativas de Operaciones vs Crédito (bug de Jira PD).
    # jira_get (/rest/api/3/issue/{key}) siempre retorna el valor real correcto.
    print('Sincronizando REC/OT con jira_get (endpoint individual — valores exactos)...')
    rec_count=0; rec_total=0
    for mk_rec in list(jira_data.keys()):
        real_fields=jira_get(mk_rec, ['customfield_11094','customfield_11091'])
        if real_fields:
            r_rec=num(real_fields.get('customfield_11094'), mk_rec+' 11094')
            r_ot =0
            jira_data[mk_rec]['l3']=l3_date(real_fields.get('customfield_11091'))
            jira_data[mk_rec]['rec']=r_rec
            jira_data[mk_rec]['ot']=r_ot
            if r_rec>0: rec_count+=1; rec_total+=r_rec
    print('  REC: '+str(rec_count)+' MOs con valor > 0  Total: USD '+str(rec_total))

    # SYNC Capital de Trabajo (customfield_11566) — sin caché
    ct_issues_jira=jira_post(
        "project = MO AND customfield_11566 > 0 ORDER BY key ASC",
        ["customfield_11566"], 100)
    ct_map_jira={}
    for ci in ct_issues_jira:
        ct_v=num(ci['fields'].get('customfield_11566'), ci['key']+' 11566')
        if ct_v>0: ct_map_jira[ci['key']]=ct_v; jira_data[ci['key']]['ct']=ct_v if ci['key'] in jira_data else ct_v
    for mk_z in list(jira_data.keys()):
        if mk_z not in ct_map_jira: jira_data[mk_z].setdefault('ct',0)
    print('  CT total: USD '+str(sum(ct_map_jira.values()))+'  MOs: '+str(len(ct_map_jira)))
    # ── PASO 2: ESTADOS (Opcion B) ────────────────────────────────────────────────
    print("\n[2/3] ESTADOS — Conteos done/prog/todo...")
    
    # ALL_SW_DYN incluye SW hardcoded + detectados dinámicamente
    all_sw_set = set(list(KNOWN_TOTALS.keys()) + [v["sw"] for v in jira_data.values() if v["sw"]])
    ALL_SW_DYN = ",".join(all_sw_set)
    
    # ── ÁMBITO POR ÉPICA ─────────────────────────────────────────────────────────
    # Algunos proyectos de plan (p.ej. TJ) son un espacio compartido con muchas épicas.
    # Para esas iniciativas solo se cuentan las tareas que cuelgan de SU épica
    # (hijos y subtareas), no todo el proyecto.
    EPIC_SCOPE_DEF = {"TJ": "TJ-1416"}   # TJ → MO-139 "Contact IA" = épica TJ-1416 "Contacto IA"
    EPIC_SCOPE = {}
    _jira_all_raw = jira_all
    for _pj,_epic in EPIC_SCOPE_DEF.items():
        if _pj not in all_sw_set: continue
        _scope=set(); _level=[_epic]
        for _depth in range(4):
            _next=[]
            for _i in range(0,len(_level),150):
                _chunk=_level[_i:_i+150]
                _jql="parent in ("+",".join(_chunk)+")"
                for _it in _jira_all_raw(_jql,["summary"],100,10):
                    if _it["key"] not in _scope:
                        _scope.add(_it["key"]); _next.append(_it["key"])
            if not _next: break
            _level=_next
        if _scope:
            EPIC_SCOPE[_pj]=_scope
            print("  Ámbito "+_pj+": solo épica "+_epic+" → "+str(len(_scope))+" issues (hijos + subtareas)")
        else:
            print("  AVISO: ámbito de épica "+_epic+" vacío — se usa todo el proyecto "+_pj)
    def _fuera_de_ambito(it):
        k=it.get("key","")
        pj=k.split("-")[0]
        return pj in EPIC_SCOPE and k not in EPIC_SCOPE[pj]
    def jira_all(jql, fields=None, per_page=100, max_pages=8):
        return [i for i in _jira_all_raw(jql,fields,per_page,max_pages) if not _fuera_de_ambito(i)]
    _jira_post_raw = jira_post
    def jira_post(jql, fields=None, max_results=100):
        return [i for i in _jira_post_raw(jql,fields,max_results) if not _fuera_de_ambito(i)]

    # Query A: no-done CON fecha
    nd_fecha=jira_all(
        "project in ("+ALL_SW_DYN+") AND due >= '2020-01-01' AND statusCategory != Done AND resolution = Unresolved "
        "ORDER BY project ASC",["summary","status","duedate","assignee","project"],100,8)
    
    # Query B: no-done SIN fecha
    nd_nodate=jira_all(
        "project in ("+ALL_SW_DYN+") AND due is EMPTY AND statusCategory != Done AND resolution = Unresolved "
        "ORDER BY project ASC",["status","project"],100,5)
    
    tot_A,prog_A=count_by_proj(nd_fecha)
    tot_B,prog_B=count_by_proj(nd_nodate)
    print("  no-done-con-fecha: "+str(len(nd_fecha))+" | no-done-sin-fecha: "+str(len(nd_nodate)))
    
    # Query C: done — contar directamente (elimina dependencia de KNOWN_TOTALS)
    nd_done=jira_all(
        "project in ("+ALL_SW_DYN+") AND statusCategory = Done ORDER BY project ASC",
        ["project"],100,30)
    tot_C,_=count_by_proj(nd_done)
    print("  done: "+str(len(nd_done))+" issues")

    sw_counts={}
    all_sw_keys=set(list(KNOWN_TOTALS.keys())+list(tot_A.keys())+list(tot_B.keys())+list(tot_C.keys()))
    for sw in all_sw_keys:
        nd_f=tot_A.get(sw,0); nd_n=tot_B.get(sw,0)
        not_done=nd_f+nd_n
        done=tot_C.get(sw,0)  # count dinámico desde Jira
        total=done+not_done
        prog=prog_A.get(sw,0)+prog_B.get(sw,0)
        todo=max(0,not_done-prog)
        sw_counts[sw]=(total,done,prog,todo,0)
    
    # ── PASO 3: LISTAS ───────────────────────────────────────────────────────────
    print("\n[3/3] LISTAS — Late, Semana, Proximas...")
    
    # Tardías
    late_issues=jira_all(   # paginado: antes jira_post cortaba en 100 y se perdian atrasadas
        "project in ("+ALL_SW_DYN+") AND due < '"+TODAY+"' AND statusCategory != Done AND resolution = Unresolved AND status not in ('Bloqueada','Bloqueado','Blocked') "
        "ORDER BY project ASC, due ASC",
        ["summary","status","duedate","assignee","project","parent"],100,10)
    late_by_mo=defaultdict(list)
    for i in late_issues:
        if "fields" not in i: continue
        if i["fields"]["status"].get("statusCategory",{}).get("key","")=="done": continue
        if i["fields"]["status"]["name"] in ("Bloqueada","Bloqueado","Blocked"): continue  # excluir bloqueadas de atrasadas
        sw=i["fields"]["project"]["key"]; mo=SW_TO_MO.get(sw); f=i["fields"]
        if mo:
            _lpf=f.get("parent"); _lps=""; _les=""
            if _lpf:
                _lpt=_lpf.get("fields",{}).get("issuetype",{}).get("name","")
                _lsum=clean(_lpf.get("fields",{}).get("summary",""))
                if _lpt=="Epic": _les=_lsum
                else: _lps=_lsum
            late_by_mo[mo].append({"key":i["key"],"summary":clean(f["summary"]),
                "due":f.get("duedate",""),
                "assignee":clean((f.get("assignee") or {}).get("displayName","Sin asignar")),
                "status":f["status"]["name"],"ps":_lps,"es":_les})
    
    # Actualizar late en sw_counts
    for sw in sw_counts:
        mo=SW_TO_MO.get(sw,"")
        t,d,p,td,_=sw_counts[sw]
        sw_counts[sw]=(t,d,p,td,len(late_by_mo.get(mo,[])))

    # Verificar sin responsable: consultar assignee REAL para candidatos

    # Verificar atrasadas: confirmar que siguen sin-done y con due < today
    _VCACHE = {}
    def verify_by_keys(keys_list, fields):
        """Verifica campo real via /rest/api/3/issue/{key} (exacto) — en paralelo y con cache por corrida"""
        if not keys_list: return []
        _fk = tuple(fields)
        todo = [k for k in dict.fromkeys(keys_list) if (k,_fk) not in _VCACHE]
        if todo:
            with ThreadPoolExecutor(max_workers=12) as _ex:
                for _k,_f in zip(todo, _ex.map(lambda k: jira_get(k, fields), todo)):
                    _VCACHE[(_k,_fk)] = _f
        return [{'key':k,'fields':_VCACHE[(k,_fk)]} for k in keys_list if _VCACHE.get((k,_fk)) is not None]


    late_keys=[t['key'] for mo in late_by_mo.values() for t in mo]
    if late_keys:
        verified_late=verify_by_keys(late_keys, ['duedate','status'])
        late_false={v['key'] for v in verified_late if (
            not v['fields'].get('duedate')                                            # sin fecha real
            or v['fields'].get('duedate','')>=TODAY                                   # fecha cambió al futuro
            or v['fields']['status'].get('statusCategory',{}).get('key','')=='done'   # completada
        or v['fields']['status'].get('name','') in ('Bloqueada','Bloqueado','Blocked')  # bloqueado
            or v['fields']['status'].get('name','') in                                # estados done
               ('Terminado','Done','Cerrado','Resuelto','Closed','Resolved'))}
        if late_false:
            print('  Atrasadas: '+str(len(late_false))+' tareas incorrectas → removiendo')
            for mo_k in list(late_by_mo.keys()):
                late_by_mo[mo_k]=[t for t in late_by_mo[mo_k] if t['key'] not in late_false]
    total_late=sum(len(v) for v in late_by_mo.values())
    print("  Tardias: "+str(total_late))
    
    # Esta semana
    week_issues=jira_all(
        "project in ("+ALL_SW_DYN+") AND due >= '"+TODAY+"' AND due <= '"+WEEK_END+"' "
        "AND statusCategory != Done AND resolution = Unresolved ORDER BY project ASC, due ASC",
        ["summary","status","duedate","assignee","project","parent"],100,3)
    week_by_mo=defaultdict(list)
    for i in week_issues:
        if "fields" not in i: continue
        if i["fields"]["status"].get("statusCategory",{}).get("key","")=="done": continue
        sw=i["fields"]["project"]["key"]; mo=SW_TO_MO.get(sw); f=i["fields"]
        if mo:
            _wpf=f.get("parent"); _wps=""; _wes=""
            if _wpf:
                _wpt=_wpf.get("fields",{}).get("issuetype",{}).get("name","")
                _wsum=clean(_wpf.get("fields",{}).get("summary",""))
                if _wpt=="Epic": _wes=_wsum
                else: _wps=_wsum
            week_by_mo[mo].append({"key":i["key"],"summary":clean(f["summary"]),
                "due":f.get("duedate",""),
                "assignee":clean((f.get("assignee") or {}).get("displayName","Sin asignar")),
                "status":f["status"]["name"],"ps":_wps,"es":_wes})
    total_week=sum(len(v) for v in week_by_mo.values())
    print("  Semana: "+str(total_week))
    
    # ── SIN FECHA y SIN RESPONSABLE — solución triple capa ─────────────────────
    # Problema: el batch API puede devolver duedate=null aunque el issue tenga fecha
    # Solución: combinar valor del API + conjunto de tareas con fecha confirmada por JQL

    # Paso A: obtener TODAS las tareas no-done con sus campos reales del API
    print('Sin fecha + Sin responsable...')
    all_nondone=jira_all(
        "project in ("+ALL_SW_DYN+") AND statusCategory != Done AND resolution = Unresolved AND status not in ('Bloqueada','Bloqueado','Blocked') ORDER BY project ASC",
        ["summary","status","duedate","assignee","project","parent"],100,50)
    _nd_total=len(all_nondone)

    # Construir parent_map para jerarquía (task → parent → epic)
    parent_map={}
    for _iss in all_nondone:
        _pf=_iss["fields"].get("parent")
        if _pf:
            _ptype=_pf.get("fields",{}).get("issuetype",{}).get("name","")
            parent_map[_iss["key"]]={
                "key": _pf.get("key",""),
                "sum": clean(_pf.get("fields",{}).get("summary","")),
                "type": _ptype
            }

    def get_ps_es(task_key):
        """Obtiene parent summary (ps) y epic summary (es) para una tarea"""
        pm=parent_map.get(task_key,{})
        if not pm: return "",""
        if pm["type"]=="Epic": return "",pm["sum"]
        # Parent no es epic — buscar grandparent
        gp=parent_map.get(pm["key"],{})
        if gp.get("type")=="Epic": return pm["sum"],gp["sum"]
        return pm["sum"],""

    def get_ps_es_verified_batch(task_keys):
        """Último recurso, EN LOTE: cuando parent_map (batch en memoria) no tiene
        el dato — en vez de 1-2 llamadas individuales POR TAREA (lo que con ~150
        tareas se volvió ~300 llamadas secuenciales y tumbó el cron por 40+ min,
        causando ejecuciones encimadas que chocan al hacer push — ver incidente
        2026-09-20/21), resuelve TODO el lote con máximo un puñado de consultas
        'key in (...)' batch, sin importar cuántas tareas sean.
        Devuelve {task_key: (ps, es)}.
        """
        result = {k: ("", "") for k in task_keys}
        if not task_keys: return result

        def chunks(lst, n=80):
            for i in range(0, len(lst), n): yield lst[i:i+n]

        # Paso 1: parent inmediato de cada tarea, en lote
        parent_of = {}   # task_key -> {"key":..,"type":..,"sum":..}
        for ch in chunks(list(task_keys)):
            issues = jira_post("key in ("+",".join(ch)+")", ["parent"], len(ch))
            for iss in issues:
                pf = iss.get("fields",{}).get("parent")
                if not pf: continue
                parent_of[iss["key"]] = {
                    "key": pf.get("key",""),
                    "type": pf.get("fields",{}).get("issuetype",{}).get("name",""),
                    "sum": clean(pf.get("fields",{}).get("summary",""))
                }

        # Paso 2: para los parents que NO son Epic, buscar su propio parent (grandparent), en lote
        need_grandparent = sorted({v["key"] for v in parent_of.values() if v["type"]!="Epic" and v["key"]})
        grandparent_of = {}
        for ch in chunks(need_grandparent):
            issues = jira_post("key in ("+",".join(ch)+")", ["parent"], len(ch))
            for iss in issues:
                gpf = iss.get("fields",{}).get("parent")
                if gpf and gpf.get("fields",{}).get("issuetype",{}).get("name","")=="Epic":
                    grandparent_of[iss["key"]] = clean(gpf.get("fields",{}).get("summary",""))

        # Ensamblar resultado
        for k in task_keys:
            pm = parent_of.get(k)
            if not pm: continue
            if pm["type"]=="Epic":
                result[k] = ("", pm["sum"])
            else:
                result[k] = (pm["sum"], grandparent_of.get(pm["key"],""))
        return result
    print('  No-done total: '+str(_nd_total)+(' ⚠️ POSIBLE TRUNCADO (llegó al límite)' if _nd_total==5000 else ''))

    # Paso B: obtener conjunto de tareas con fecha CONFIRMADA por JQL
    # (cubre tareas pasadas y futuras confirmadas por el índice JQL)
    future_dated=jira_all(
        "project in ("+ALL_SW_DYN+") AND due > '"+TODAY+"' AND statusCategory != Done AND resolution = Unresolved ORDER BY project ASC",
        ["project"],100,15)
    # Combinar late, week y future para el set de claves CON fecha confirmada

    # Query de tareas con assignee CONFIRMADO (resuelve índice JQL desactualizado)
    # Similar a confirmed_dated_keys para fechas
    confirmed_assigned=jira_all(
        "project in ("+ALL_SW_DYN+") AND assignee is not EMPTY AND statusCategory != Done AND resolution = Unresolved ORDER BY project ASC",
        ["project"],100,30)
    confirmed_assigned_keys=set(i2['key'] for i2 in confirmed_assigned)
    print('  Tareas con assignee confirmado: '+str(len(confirmed_assigned_keys)))
    confirmed_dated_keys=set()
    for iss in list(late_issues)+list(week_issues)+future_dated:
        confirmed_dated_keys.add(iss['key'])
    print('  Claves con fecha confirmada: '+str(len(confirmed_dated_keys)))

    # Paso C: clasificar en sin fecha y sin responsable
    nodt_by_mo=defaultdict(list)
    noown_by_mo=defaultdict(list)
    inprog_by_mo=defaultdict(list)
    for task in all_nondone:
        if 'fields' not in task: continue
        tf=task['fields']
        if tf['status'].get('statusCategory',{}).get('key','')=='done': continue
        if tf['status'].get('name','') in ('Bloqueada','Bloqueado','Blocked'): continue
        sw_t=tf.get('project',{}).get('key',''); mo_t=SW_TO_MO.get(sw_t)
        if not mo_t: continue
        real_due=tf.get('duedate')    # valor REAL del API
        real_asn=tf.get('assignee')   # valor REAL del API
        _ps,_es=get_ps_es(task['key'])
        t_data={'key':task['key'],'summary':clean(tf.get('summary') or ''),
            'due':real_due or '','assignee':clean((real_asn or {}).get('displayName','Sin asignar')),
            'status':tf['status']['name'],'ps':_ps,'es':_es}
        # SIN FECHA: sin date en API Y no está en confirmed_dated_keys
        # Doble verificación para manejar inconsistencias del API de Jira
        has_date = bool(real_due) or task['key'] in confirmed_dated_keys
        if not has_date:
            nodt_by_mo[mo_t].append(t_data)
        # SIN RESPONSABLE: assignee es None en el API
        if real_asn is None and task['key'] not in confirmed_assigned_keys:
            noown_by_mo[mo_t].append({**t_data,'assignee':'Sin asignar'})


        # EN CURSO: status es En curso / In progress / Dev en progreso
        if tf['status'].get('name','').strip().lower() in ('en curso','in progress','dev en progreso','en ejecución'):
            inprog_by_mo[mo_t].append(t_data)
    # VERIFICACIÓN INDIVIDUAL: para tasks sin fecha según batch API,
    # verificar por proyecto directamente (resuelve inconsistencia Jira API)
    sinf_keys_by_proj = defaultdict(list)
    for mo_v, tasks_v in nodt_by_mo.items():
        sw_v = MO_TO_SW.get(mo_v, '')
        for t_v in tasks_v:
            sinf_keys_by_proj[sw_v].append(t_v['key'])

    # Para cada proyecto con tasks sin fecha, verificar duedate real
    real_dated = set()  # keys que en realidad SÍ tienen fecha
    for sw_v, keys_v in sinf_keys_by_proj.items():
        if not keys_v: continue
        # Query por proyecto y claves específicas, en lotes de 100
        for _i in range(0, len(keys_v), 100):
            chunk = ','.join(keys_v[_i:_i+100])
            verified = jira_post(
                'key in (' + chunk + ') AND due is not EMPTY',
                ['duedate'], 100)
            for viss in verified:
                if viss.get('fields', {}).get('duedate'):
                    real_dated.add(viss['key'])

    # Eliminar de sin fecha los que sí tienen fecha real
    if real_dated:
        print('  Tareas con fecha real encontradas: ' + str(len(real_dated)))
        for mo_v in list(nodt_by_mo.keys()):
            nodt_by_mo[mo_v] = [t for t in nodt_by_mo[mo_v]
                if t['key'] not in real_dated]

    # Post-filtro de seguridad noown
    for _mo in list(noown_by_mo.keys()):
        noown_by_mo[_mo]=[t for t in noown_by_mo[_mo]
            if not t.get('assignee') or t.get('assignee')=='Sin asignar']


    # ── VERIFICACIÓN DIRECTA POR KEY — la única fuente confiable ────────────────
    # El índice JQL puede estar desactualizado. Consultamos directamente por key
    # para obtener los valores REALES de assignee y duedate.
    noown_keys=[t['key'] for mo in noown_by_mo.values() for t in mo]
    if noown_keys:
        verified_noown=verify_by_keys(noown_keys, ['assignee'])
        real_assigned={v['key'] for v in verified_noown if v['fields'].get('assignee')}
        if real_assigned:
            print('  Sin responsable: '+str(len(real_assigned))+' tareas tienen assignee real → removiendo')
            for mo_k in list(noown_by_mo.keys()):
                noown_by_mo[mo_k]=[t for t in noown_by_mo[mo_k] if t['key'] not in real_assigned]

    # Verificar sin fecha: consultar duedate REAL para candidatos
    nodt_keys=[t['key'] for mo in nodt_by_mo.values() for t in mo]
    if nodt_keys:
        verified_nodt=verify_by_keys(nodt_keys, ['duedate'])
        real_dated2={v['key'] for v in verified_nodt if v['fields'].get('duedate')}
        if real_dated2:
            print('  Sin fecha: '+str(len(real_dated2))+' tareas tienen duedate real → removiendo')
            for mo_k in list(nodt_by_mo.keys()):
                nodt_by_mo[mo_k]=[t for t in nodt_by_mo[mo_k] if t['key'] not in real_dated2]
    total_nodt=sum(len(v) for v in nodt_by_mo.values())
    total_noown=sum(len(v) for v in noown_by_mo.values())

    # ════════════════════════════════════════════════════════════════
    # VERIFICACIÓN FINAL — jira_get (endpoint individual, no batch)
    # Resuelve el índice JQL desactualizado de Jira.
    # ════════════════════════════════════════════════════════════════

    # (verify_by_keys paralelo definido arriba)

    # ── 1. Atrasadas: verificar duedate y status real ───────────────
    _bl=sum(len(v) for v in late_by_mo.values())
    late_keys=[t['key'] for mo in late_by_mo.values() for t in mo]
    if late_keys:
        vl=verify_by_keys(late_keys,['duedate','status'])
        lf={v['key'] for v in vl if(
            not v['fields'].get('duedate')
            or v['fields'].get('duedate','')>=TODAY
            or v['fields']['status'].get('statusCategory',{}).get('key','')=='done'
            or v['fields']['status'].get('name','') in
               ('Terminado','Done','Cerrado','Resuelto','Cerrada','Terminada','Closed','Resolved'))}
        if lf:
            for mk in list(late_by_mo.keys()):
                late_by_mo[mk]=[t for t in late_by_mo[mk] if t['key'] not in lf]
        print('  Atrasadas verificadas: '+str(_bl)+' → '+str(sum(len(v) for v in late_by_mo.values())))
        total_late=sum(len(v) for v in late_by_mo.values())

    # ── 2. Sin fecha: verificar duedate real ────────────────────────
    _bn=sum(len(v) for v in nodt_by_mo.values())
    nodt_keys=[t['key'] for mo in nodt_by_mo.values() for t in mo]
    if nodt_keys:
        vn=verify_by_keys(nodt_keys,['duedate'])
        nf={v['key'] for v in vn if v['fields'].get('duedate') or v['fields'].get('status',{}).get('name','') in ('Bloqueada','Bloqueado','Blocked')}
        if nf:
            for mk in list(nodt_by_mo.keys()):
                nodt_by_mo[mk]=[t for t in nodt_by_mo[mk] if t['key'] not in nf]
        print('  Sin fecha verificadas: '+str(_bn)+' → '+str(sum(len(v) for v in nodt_by_mo.values())))
        total_nodt=sum(len(v) for v in nodt_by_mo.values())

    # ── 3. Sin responsable: verificar assignee real ─────────────────
    _bo=sum(len(v) for v in noown_by_mo.values())
    noown_keys=[t['key'] for mo in noown_by_mo.values() for t in mo]
    if noown_keys:
        vo=verify_by_keys(noown_keys,['assignee'])
        ra={v['key'] for v in vo if v['fields'].get('assignee') or v['fields'].get('status',{}).get('name','') in ('Bloqueada','Bloqueado','Blocked')}
        if ra:
            for mk in list(noown_by_mo.keys()):
                noown_by_mo[mk]=[t for t in noown_by_mo[mk] if t['key'] not in ra]
        print('  Sin resp verificadas: '+str(_bo)+' → '+str(sum(len(v) for v in noown_by_mo.values())))
        total_noown=sum(len(v) for v in noown_by_mo.values())

    print('✅ LISTAS FINALES: Atrasadas='+str(total_late)+' SinFecha='+str(total_nodt)+' SinResp='+str(total_noown))
    print('  Sin fecha: '+str(total_nodt))
    print('  Sin responsable: '+str(total_noown))
    # ── ACTUALIZAR HTML ───────────────────────────────────────────────────────────
    print("\nActualizando HTML...")
    html,sha=gh_get("index.html")

    # Limpiar frente en HTML para iniciativas que Jira ya no tiene con frente+subfrente
    # Esto permite que el filtro JS DATA.filter() las excluya correctamente
    _all_mo_html=set(re.findall(r"key:'(MO-\d+)'",html[:html.find('var LATE_TASKS')]))
    _valid_mo=set(jira_data.keys())|STATIC_VISIBLE
    for _ex_mo in _all_mo_html - _valid_mo:
        html=re.sub(r"(key:'"+re.escape(_ex_mo)+r"'[^,\n]*?,frente:')[^']*'",
                   lambda m: m.group(1)+"'", html, count=1)
    
    # 0. INSERTAR iniciativas nuevas de Jira que aun no existen en DATA
    _di=html.find('var DATA = [')
    _de=html.find('\n];',_di) if _di>=0 else -1
    if _de>0:
        _esc=lambda x: str(x).replace('\\','\\\\').replace("'","\\'")
        _nuevas=[]
        for mk,vals in jira_data.items():
            if ("key:'"+mk+"'") in html[_di:_de]: continue
            _nuevas.append("{key:'"+mk+"',frente:'"+_esc(vals["frente"])+"',subfrente:'"+_esc(vals["subfrente"])
                +"',summary:'"+_esc(vals["summary"])+"',status:'"+_esc(vals["status"])+"',cat:'"+_esc(vals.get("cat",""))
                +"',owner:'"+_esc(vals["owner"])+"',pais:'"+_esc(vals["pais"])+"',rec:"+str(vals["rec"])+",ot:"+str(vals["ot"])
                +",ct:"+str(vals.get("ct",0))+",l3:'"+vals.get("l3","")+"',url:'https://hubdigitaljamar.atlassian.net/browse/"+mk+"',sw:'"+_esc(vals["sw"])+"',tasks:null}")
            print("  NUEVA iniciativa insertada en DATA: "+mk)
        if _nuevas:
            _pre=html[:_de].rstrip()
            if not _pre.endswith(','): _pre+=','
            html=_pre+"\n"+",\n".join(_nuevas)+html[_de:]

    # 1. SYNC ESTRUCTURAL: actualizar cada campo por MO
    changed=0
    for mk,vals in jira_data.items():
        base=r"(key:'"+re.escape(mk)+r"'"
        # summary
        old_sm=re.search(r"key:'"+re.escape(mk)+r"'[^,\n]*?,frente:'[^']*',subfrente:'[^']*',summary:'([^']*)'",html)
        # frente, subfrente, summary en secuencia
        if vals["frente"]:
            html=re.sub(r"(key:'"+re.escape(mk)+r"'[^,\n]*?,frente:')[^']*'",
                        r"\g<1>"+vals["frente"]+"'",html,count=1)
        if vals["subfrente"]:
            html=re.sub(r"(key:'"+re.escape(mk)+r"'[^,\n]*?,frente:'[^']*',subfrente:')[^']*'",
                        r"\g<1>"+vals["subfrente"]+"'",html,count=1)
        if vals["summary"]:
            html=re.sub(r"(key:'"+re.escape(mk)+r"'[^,\n]*?,frente:'[^']*',subfrente:'[^']*',summary:')[^']*'",
                        lambda m,v=vals["summary"]: m.group(1)+v+"'",html,count=1)
        # status
        html=re.sub(r"(key:'"+re.escape(mk)+r"'[^,\n]*?,frente:'[^']*',subfrente:'[^']*',summary:'(?:[^'\\]|\\.)*',status:')[^']+'",
                    lambda m,v=vals["status"]: m.group(1)+v+"'",html,count=1)
        # owner
        html=re.sub(r"(key:'"+re.escape(mk)+r"'[^}]*?owner:')[^']*'",
                    lambda m,v=vals["owner"]: m.group(1)+v+"'",html,count=1)
        # pais
        if vals["pais"]:
            html=re.sub(r"(key:'"+re.escape(mk)+r"'[^}]*?pais:')[^']*'",
                        lambda m,v=vals["pais"]: m.group(1)+v+"'",html,count=1)
        # rec y ot — SIEMPRE actualizar desde jira_data (valor actual de KPI impacto)
        rec_v=str(vals.get('rec',0) or 0)
        ot_v =str(vals.get('ot',0)  or 0)
        # Actualizar siempre, incluso si es 0 (para reflejar cambios en Jira)
        html=re.sub(r"(key:'"+re.escape(mk)+r"'[^}]*?,rec:)\d+",
                   lambda m,v=rec_v: m.group(1)+v,html,count=1)
        html=re.sub(r"(key:'"+re.escape(mk)+r"'[^}]*?,ot:)\d+",
                   lambda m,v=ot_v: m.group(1)+v,html,count=1)
        # Fecha L3 (customfield_11091): insertar o actualizar l3:'YYYY-MM-DD' en la fila
        l3_v=vals.get('l3','') or ''
        if re.search(r"key:'"+re.escape(mk)+r"'[^\n]*?,l3:'[^']*'",html):
            html=re.sub(r"(key:'"+re.escape(mk)+r"'[^\n]*?,l3:')[^']*'",
                        lambda m,v=l3_v: m.group(1)+v+"'",html,count=1)
        else:
            html=re.sub(r"(key:'"+re.escape(mk)+r"'[^\n]*?),url:'",
                        lambda m,v=l3_v: m.group(1)+",l3:'"+v+"',url:'",html,count=1)
        # Capital de Trabajo: agregar ct si no existe, o actualizar si ya existe
        # Capital de Trabajo: ct entre ot y url en DATA
        ct_v_=str(jira_data[mk].get('ct',0) or 0)
        html=re.sub(
            r"(key:'"+re.escape(mk)+r"'[^\n]*?,ct:)\d+",
            lambda m,v=ct_v_: m.group(1)+v, html, count=1)
        # cat (categoría: Caso de Negocio / Habilitadora / MVP)
        if vals.get('cat'):
            html=re.sub(r"(key:'"+re.escape(mk)+r"'[^}]*?,cat:')[^']*'",
                        lambda m,v=vals['cat']: m.group(1)+v+"'",html,count=1)
        # sw (desde SW_TO_MO reversa + issuelinks)
        sw_val = vals["sw"] or MO_TO_SW.get(mk,"")
        if sw_val:
            html=re.sub(r"(key:'"+re.escape(mk)+r"'[^}]*?sw:')[^']*'",
                        lambda m,v=sw_val: m.group(1)+v+"'",html,count=1)
        changed+=1
    
    print("  Iniciativas sincronizadas: "+str(changed))
    
    # 2. Tasks counts
    for sw,(t,d,p,td,l) in sw_counts.items():
        nt="tasks:{total:"+str(t)+",done:"+str(d)+",prog:"+str(p)+",todo:"+str(td)+",late:"+str(l)+"}"
        nt2="{total:"+str(t)+",done:"+str(d)+",prog:"+str(p)+",todo:"+str(td)+",late:"+str(l)+"}"
        html=re.sub(r"('"+re.escape(sw)+r"'\s*:\s*\{[^}]*?)tasks\s*:\s*(?:\{[^}]+\}|null)",
                    lambda m,v=nt: m.group(1)+v,html,count=1)
        mo=SW_TO_MO.get(sw)
        if mo:
            html=re.sub(r"(key:'"+re.escape(mo)+r"'[^}]*?,tasks:)(\{[^}]+\}|null)",
                        lambda m,v=nt2: m.group(1)+v,html,count=1)
    
    # 2do paso: rellenar ps/es faltante en TODAS las listas usando parent_map (batch, en memoria)
    # IMPORTANTE: debe correr ANTES de serializar LATE_TASKS/WEEK_TASKS/NO_DATE_TASKS/NO_OWNER_TASKS,
    # si no, el fix nunca llega al HTML (bug encontrado: antes corría después del replace_var)
    # NOTA: parent_map solo tiene issues NO terminados (viene de all_nondone), así que si el
    # padre/story intermedio ya está Done, get_ps_es() nunca encuentra el Epic — por eso TODO
    # task con 'es' faltante (no solo el caso "ambos vacíos") debe caer a verificación individual.
    _sin_epic=[]
    for _by_mo_dict in [late_by_mo, week_by_mo, inprog_by_mo, nodt_by_mo, noown_by_mo]:
        for _mo_k in _by_mo_dict:
            for _t in _by_mo_dict[_mo_k]:
                if not _t.get('es'):
                    _ps2,_es2=get_ps_es(_t['key'])
                    if _es2: _t['es']=_es2
                    if not _t.get('ps') and _ps2: _t['ps']=_ps2
                    if not _t.get('es'):
                        _sin_epic.append(_t)
    # 3er paso: para lo que ni parent_map (batch en memoria) tenía — resolver EN LOTE
    # (batch queries 'key in (...)', no una llamada por tarea — ver nota arriba)
    if _sin_epic:
        print('  Jerarquia: '+str(len(_sin_epic))+' tareas sin es(epic) via batch → resolviendo en lote')
        _resueltos = get_ps_es_verified_batch([_t['key'] for _t in _sin_epic])
        for _t in _sin_epic:
            _ps4,_es4 = _resueltos.get(_t['key'], ("",""))
            if _es4: _t['es']=_es4
            if not _t.get('ps') and _ps4: _t['ps']=_ps4

    # 3. Listas (ya con ps/es completos)
    html=replace_var(html,"LATE_TASKS",  build_var("LATE_TASKS", late_by_mo,  str(total_late)+" tardias"))
    html=replace_var(html,"WEEK_TASKS",  build_var("WEEK_TASKS", week_by_mo,  str(total_week)+" esta semana"))
    html=replace_var(html,"NO_DATE_TASKS",build_var("NO_DATE_TASKS",nodt_by_mo,str(total_nodt)+" sin fecha"))
    # Post-filtro: eliminar tareas que llegaron con assignee real
    html=replace_var(html,"NO_OWNER_TASKS",build_var("NO_OWNER_TASKS",noown_by_mo,str(total_noown)+" sin responsable"))

    # Verificar fechas reales de tasks en curso (batch API puede tener stale duedate)
    inprog_nodate_keys=[t['key'] for mo in inprog_by_mo.values() for t in mo if not t.get('due')]
    if inprog_nodate_keys:
        vi=verify_by_keys(inprog_nodate_keys,['duedate'])
        date_map={v['key']:v['fields'].get('duedate') for v in vi if v['fields'].get('duedate')}
        if date_map:
            print('  En curso: '+str(len(date_map))+' tareas con fecha real encontrada → actualizando')
            for mo in inprog_by_mo.values():
                for t in mo:
                    if t['key'] in date_map: t['due']=date_map[t['key']]
    total_inprog=sum(len(v) for v in inprog_by_mo.values())
    html=replace_var(html,"INPROG_TASKS",build_var("INPROG_TASKS",inprog_by_mo,str(total_inprog)+" en curso"))
    
    now_str=datetime.now().strftime("%H:%M")
    # Safety check: no subir HTML si está incompleto (guardia anti-corrupción)
    # El HTML completo debe tener las 4 variables JS y ser >200KB
    _html_ok = (
        html.count('var LATE_TASKS') >= 1 and
        html.count('var WEEK_TASKS') >= 1 and
        html.count('var NO_DATE_TASKS') >= 1 and
        html.count('var NO_OWNER_TASKS') >= 1 and
        html.count('var INPROG_TASKS') >= 1 and
        len(html) > 200000
    )
    if not _html_ok:
        print('❌ ABORT: HTML incompleto ('+str(len(html))+'B, missing vars) — no se sube')
        return
    print('✅ HTML OK: '+str(len(html)//1024)+'KB, todas las variables presentes')
    result=gh_put("index.html",html,sha,
        "auto v2.0: sync+estados+listas — "+TODAY+" "+now_str+" COT")
    print("\n✅ Commit: "+result["commit"]["sha"][:7])
    print("   Sync:"+str(changed)+" MO | Late:"+str(total_late)+" | Semana:"+str(total_week)+" | Proximas:"+str(total_nodt))

    # ── Actualizar rama gh-pages para GitHub Pages (legacy build) ─────────────
    try:
        # Obtener sha del HTML recién commiteado
        html_info_req=urllib.request.Request(
            "https://api.github.com/repos/"+GH_REPO+"/contents/index.html",
            headers=gh_headers())
        with urllib.request.urlopen(html_info_req) as ri:
            html_info=json.loads(ri.read())
        html_file_sha=html_info["sha"]

        # .nojekyll blob
        nj_req=urllib.request.Request(
            "https://api.github.com/repos/"+GH_REPO+"/git/blobs",
            data=json.dumps({"content":"","encoding":"utf-8"}).encode(),
            headers=gh_headers(),method="POST")
        with urllib.request.urlopen(nj_req) as ri:
            nj_sha=json.loads(ri.read())["sha"]

        # Tree con index.html + .nojekyll
        tree_req=urllib.request.Request(
            "https://api.github.com/repos/"+GH_REPO+"/git/trees",
            data=json.dumps({"tree":[
                {"path":"index.html","mode":"100644","type":"blob","sha":html_file_sha},
                {"path":".nojekyll","mode":"100644","type":"blob","sha":nj_sha}
            ]}).encode(),headers=gh_headers(),method="POST")
        with urllib.request.urlopen(tree_req) as ri:
            tree_sha=json.loads(ri.read())["sha"]

        # Obtener sha actual de gh-pages
        ghp_ref_req=urllib.request.Request(
            "https://api.github.com/repos/"+GH_REPO+"/git/ref/heads/gh-pages",
            headers=gh_headers())
        with urllib.request.urlopen(ghp_ref_req) as ri:
            ghp_sha=json.loads(ri.read())["object"]["sha"]

        # Commit a gh-pages
        ghp_com_req=urllib.request.Request(
            "https://api.github.com/repos/"+GH_REPO+"/git/commits",
            data=json.dumps({"message":"deploy: "+result["commit"]["sha"][:7],
                             "tree":tree_sha,"parents":[ghp_sha]}).encode(),
            headers=gh_headers(),method="POST")
        with urllib.request.urlopen(ghp_com_req) as ri:
            ghp_new_sha=json.loads(ri.read())["sha"]

        # Update ref
        urllib.request.urlopen(urllib.request.Request(
            "https://api.github.com/repos/"+GH_REPO+"/git/refs/heads/gh-pages",
            data=json.dumps({"sha":ghp_new_sha,"force":True}).encode(),
            headers=gh_headers(),method="PATCH"))
        print("✅ gh-pages actualizado — "+ghp_new_sha[:7])
    except Exception as e_ghp:
        print("  WARN gh-pages: "+str(e_ghp)[:80])

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("="*60, file=sys.stderr)
        print("ERROR FATAL:", file=sys.stderr)
        traceback.print_exc(file=sys.stderr)
        print("="*60, file=sys.stderr)
        sys.exit(1)