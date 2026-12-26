"""Human-readable feedback shared by long-running document jobs."""
def friendly_error(error):
    detail=str(error)
    lower=detail.lower()
    if isinstance(error,PermissionError) or any(w in lower for w in ['permission','toegang geweigerd','access denied','winerror 5']):
        return 'Geen toegang tot dit bestand. Sluit het in andere programma’s of kies een andere map, bijvoorbeeld Documenten.\n\n'+detail
    if isinstance(error,OSError) and getattr(error,'errno',None)==28:
        return 'Er is onvoldoende vrije schijfruimte. Maak ruimte vrij en start dezelfde taak opnieuw.\n\n'+detail
    if any(w in lower for w in ['password','wachtwoord','ontgrendel','encrypted']):
        return 'Deze PDF is beveiligd. Open de PDF met het juiste wachtwoord voordat je deze verwerkt.\n\n'+detail
    if any(w in lower for w in ['broken document','cannot open','beschadigd','no objects','empty file']):
        return 'Deze PDF kan niet betrouwbaar worden gelezen. Probeer een nieuwe kopie van het oorspronkelijke bestand.\n\n'+detail
    return detail

def duration(seconds):
    seconds=max(0,int(seconds));minutes,seconds=divmod(seconds,60)
    return f'{minutes} min {seconds} sec' if minutes else f'{seconds} sec'

def progress_label(done,total,elapsed,baseline=0):
    done=max(0,min(int(done),max(1,total)))
    result=f'{done}/{total} • {int(done/max(1,total)*100)}% • verstreken {duration(elapsed)}'
    completed=done-baseline
    if completed>=2 and elapsed>1 and done<total:result+=' • ongeveer '+duration(elapsed/completed*(total-done))+' resterend'
    return result
