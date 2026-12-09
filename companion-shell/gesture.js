.pragma library

// A direction is a sign along the chosen axis, never a screen-edge gesture.
// Keep the undecided band around a diagonal so scrolling can keep its grab.
function intent(primary, cross, direction, threshold) {
    const along = Math.abs(primary);
    const across = Math.abs(cross);
    if (Math.max(along, across) < threshold) return 0;
    if (across > along * 1.15) return -1;
    if (along < across * 1.25) return 0;
    if (direction !== 0 && primary * direction <= 0) return -1;
    return 1;
}

// Action velocity is deliberately not extrapolated. A burst with the same
// millisecond timestamp may preserve measured same-direction momentum, but
// cannot manufacture a new flick or carry momentum through a reversal.
function actionVelocitySample(previous, delta, elapsed) {
    if (!Number.isFinite(delta) || !Number.isFinite(elapsed) || elapsed < 0 || elapsed > 150) return 0;
    if (delta === 0) return 0;
    if (elapsed === 0) return Number.isFinite(previous) && Math.sign(previous) === Math.sign(delta) ? previous : 0;
    return delta * 1000 / Math.max(8, elapsed);
}

// Rendering speed has a separate filter from gesture acceptance. Ignore
// duplicate coordinates, but accept same-timestamp position samples using the
// minimum sample interval rather than resetting the filtered velocity to zero.
function visualVelocitySample(previous, delta, elapsed, smoothing) {
    if (!Number.isFinite(delta) || !Number.isFinite(elapsed) || elapsed < 0 || elapsed > 150) return 0;
    if (delta === 0) return Number.isFinite(previous) ? previous : 0;
    var dt = Math.max(8, elapsed);
    var sample = Math.max(-4000, Math.min(4000, delta * 1000 / dt));
    if (!Number.isFinite(previous) || sample * previous <= 0) return sample;
    var filter = Number.isFinite(smoothing) ? Math.max(8, Math.min(80, smoothing)) : 32;
    var mix = 1 - Math.exp(-dt / filter);
    return previous + (sample - previous) * mix;
}

// A pause before lift smoothly removes residual visual momentum. Raw commit
// thresholds and their historical 100ms cutoff remain unchanged.
function releaseVisualVelocity(velocity, age) {
    if (!Number.isFinite(velocity) || !Number.isFinite(age) || age < 0 || age >= 100) return 0;
    var t = Math.max(0, (age - 24) / 76);
    return velocity * (1 - t * t * (3 - 2 * t));
}

// Explicit input tuning only. The original thresholds remain exact at 1×;
// the same resolved detent drives progress, rubber-band paint and commit.
// The event's actual device classification is selected at the first grab.
// A mouse (including platform-synthesized mouse input) keeps global policy.
function deviceSensitivity(distance, flick, device, factors) {
    factors = factors || {};
    function multiplier(n) { return Number.isFinite(n) ? Math.max(0.75, Math.min(1.5, n)) : 1; }
    function combine(base, factor) { return Math.max(0.75, Math.min(1.5, multiplier(base) * multiplier(factor))); }
    var prefix = device === "touch" ? "touch" : device === "touchpad" ? "touchpad" : "";
    return { distance: combine(distance, prefix ? factors[prefix + "Distance"] : 1),
        flick: combine(flick, prefix ? factors[prefix + "Flick"] : 1) };
}
function thresholds(distance, minimum, velocity, dragThreshold, distanceSensitivity, flickSensitivity) {
    function finite(n, fallback) { return Number.isFinite(n) ? n : fallback; }
    var ds = Math.max(0.75, Math.min(1.5, finite(distanceSensitivity, 1)));
    var fs = Math.max(0.75, Math.min(1.5, finite(flickSensitivity, 1)));
    var drag = Math.max(1, finite(dragThreshold, 12));
    return {
        distance: Math.max(1, finite(distance, 88) / ds),
        minimum: Math.max(drag, finite(minimum, 28) / ds),
        velocity: Math.max(1, finite(velocity, 650) / fs)
    };
}

// Dedicated local two-finger area. Freeze the last candidate at the first
// lift, commit only when both fingers have lifted, reject replacement or
// additional contacts. No velocity, commands, or global gestures involved.
function pairIdle() {
    return {stage: "idle", ids: [], initial: 0, progress: 0, candidate: 0, action: 0};
}
function pairBlocked() {
    return {stage: "blocked", ids: [], initial: 0, progress: 0, candidate: 0, action: 0};
}
// Separate local gesture factors. No flick, smoothing or spring parameter
// changes these decisions. Higher sensitivity reduces only travel detents.
// Capture sensitivity when tracking starts; a live preference change cannot
// manufacture or revoke a candidate without a new contact transaction.
function localSensitivity(value) {
    return typeof value==="number" && Number.isFinite(value)?Math.max(0.75,Math.min(1.5,value)):1;
}
function localDetents(kind,sensitivity,initialSpan) {
    var factor=localSensitivity(sensitivity);
    if(kind==="pair") return {distance:Math.max(24,Number.isFinite(initialSpan)?initialSpan*0.28:0)/factor};
    if(kind==="three") return {distance:40/factor,individual:28/factor};
    return {distance:28/factor};
}
function pairUpdate(previous, points, sensitivity) {
    var old = previous || pairIdle();
    var n = points.length;
    if (!n) {
        var result = pairIdle();
        if (old.stage === "tracking" || old.stage === "releasing") result.action = old.candidate;
        return result;
    }
    if (n > 2 || old.stage === "blocked") return pairBlocked();
    if (!points.every(function(p) {
        return Number.isFinite(p.id) && Number.isFinite(p.x) && Number.isFinite(p.y);
    })) return pairBlocked();
    if (n === 1) {
        if (old.stage === "tracking" || old.stage === "releasing") {
            if (old.ids.indexOf(points[0].id) < 0
                    || (old.stage==="releasing" && old.remaining!==points[0].id)) return pairBlocked();
            return Object.assign({}, old, {stage: "releasing", remaining:points[0].id, action: 0});
        }
        if (old.stage === "waiting" && old.ids[0] !== points[0].id) return pairBlocked();
        return {stage: "waiting", ids: [points[0].id], initial: 0, progress: 0, candidate: 0, action: 0};
    }
    if (old.stage === "releasing") return pairBlocked();
    var ids = [points[0].id, points[1].id].sort(function(a,b) {return a-b;});
    if (ids[0] === ids[1] || (old.stage === "waiting" && ids.indexOf(old.ids[0]) < 0)
            || (old.stage === "tracking" && (ids[0] !== old.ids[0] || ids[1] !== old.ids[1]))) return pairBlocked();
    var span = Math.hypot(points[0].x-points[1].x, points[0].y-points[1].y);
    if (!Number.isFinite(span)) return pairBlocked();
    // Two sufficiently separated contacts; reject noisy nearly coincident
    // starts. Relative span and absolute travel must agree.
    if (old.stage !== "tracking") {
        if (span < 20) return pairBlocked();
        return {stage: "tracking", ids: ids, initial: span, sensitivity: localSensitivity(sensitivity), progress: 0, candidate: 0, action: 0};
    }
    var change = span-old.initial;
    var detent = localDetents("pair",old.sensitivity,old.initial).distance;
    var progress = Math.max(-1, Math.min(1, change/detent));
    return {stage: "tracking", ids: ids, initial: old.initial, sensitivity: old.sensitivity, progress: progress,
        candidate: change <= -detent ? -1 : change >= detent ? 1 : 0, action: 0};
}

// Three-finger local horizontal swipe. Separate from pinch so an extra
// contact can never promote an already tracking two-finger gesture.
// Reject replacement, partial release/regrab, diagonal travel and spread.
function tripleUpdate(previous, points, sensitivity) {
    var old=previous||pairIdle(),n=points.length;
    if(!n) {
        var result=pairIdle();
        if(old.stage==="tracking"||old.stage==="releasing") result.action=old.candidate;
        return result;
    }
    if(n>3||old.stage==="blocked") return pairBlocked();
    if(!points.every(function(p){return Number.isFinite(p.id)&&Number.isFinite(p.x)&&Number.isFinite(p.y);}))
        return pairBlocked();
    // Sort contacts once: their IDs and coordinates must share this order.
    var sorted=points.slice().sort(function(a,b){return a.id-b.id;});
    var ids=sorted.map(function(p){return p.id;});
    if(ids.some(function(id,i){return i>0&&id===ids[i-1];})) return pairBlocked();
    if(old.stage==="tracking"||old.stage==="releasing"){
        if(!ids.every(function(id){return old.ids.indexOf(id)>=0;})) return pairBlocked();
        if(n<3){
            if(old.stage==="releasing" && n>old.remaining.length) return pairBlocked();
            if(old.stage==="releasing" && !ids.every(function(id){return old.remaining.indexOf(id)>=0;})) return pairBlocked();
            return Object.assign({},old,{stage:"releasing",remaining:ids,action:0});
        }
        if(old.stage==="releasing") return pairBlocked();
    }else if(old.stage==="waiting"){
        if(!old.ids.every(function(id){return ids.indexOf(id)>=0;})) return pairBlocked();
    }
    if(n<3) return Object.assign(pairIdle(),{stage:"waiting",ids:ids});
    if(old.stage!=="tracking"){
        for(var i=0;i<3;i++) for(var j=i+1;j<3;j++)
            if(Math.hypot(sorted[i].x-sorted[j].x,sorted[i].y-sorted[j].y)<18) return pairBlocked();
        return Object.assign(pairIdle(),{stage:"tracking",ids:ids,sensitivity:localSensitivity(sensitivity),origin:sorted.map(function(p){return {x:p.x,y:p.y};})});
    }
    // The three contacts have fixed arity; avoid two arrays per event.
    var dx0=sorted[0].x-old.origin[0].x, dx1=sorted[1].x-old.origin[1].x, dx2=sorted[2].x-old.origin[2].x;
    var dy0=sorted[0].y-old.origin[0].y, dy1=sorted[1].y-old.origin[1].y, dy2=sorted[2].y-old.origin[2].y;
    var x=(dx0+dx1+dx2)/3,y=(dy0+dy1+dy2)/3;
    if(!Number.isFinite(x)||!Number.isFinite(y)) return pairBlocked();
    // Every contact must travel coherently. A rotation, pinch, or drift
    // cannot trigger this swipe; the candidate can return to neutral.
    var coherent=Math.abs(dx0-x)<=18&&Math.abs(dy0-y)<=18
        &&Math.abs(dx1-x)<=18&&Math.abs(dy1-y)<=18
        &&Math.abs(dx2-x)<=18&&Math.abs(dy2-y)<=18;
    var horizontal=Math.abs(y)<=Math.max(16,Math.abs(x)*0.45);
    var detents=localDetents("three",old.sensitivity),sign=x<0?-1:1;
    var candidate=coherent&&horizontal&&Math.abs(x)>=detents.distance
        && dx0*sign>=detents.individual&&dx1*sign>=detents.individual&&dx2*sign>=detents.individual?sign:0;
    return Object.assign({},old,{progress:Math.max(-1,Math.min(1,x/detents.distance)),candidate:candidate,action:0});
}

// Explicit local corner target only. The caller owns the painted region;
// this policy never observes screen edges or another app's input.
function cornerUpdate(previous,points,inward,width,height,sensitivity) {
    var old=previous||pairIdle();
    if(!points.length){
        var result=pairIdle();
        if(old.stage==="tracking") result.action=old.candidate;
        return result;
    }
    if(old.stage==="blocked"||points.length!==1||![-1,1].includes(inward)
        ||!Number.isFinite(width)||!Number.isFinite(height)||width<88||height<88) return pairBlocked();
    var p=points[0];
    if(![p.id,p.x,p.y].every(Number.isFinite)) return pairBlocked();
    if(old.stage!=="tracking"){
        // Begin in the lower, outward half of the visible local square.
        if(p.x<0||p.x>width||p.y<height/2||p.y>height
            ||(inward===1?p.x>width/2:p.x<width/2)) return pairBlocked();
        return Object.assign(pairIdle(),{stage:"tracking",ids:[p.id],sensitivity:localSensitivity(sensitivity),origin:{x:p.x,y:p.y}});
    }
    if(old.ids[0]!==p.id) return pairBlocked();
    var x=(p.x-old.origin.x)*inward,y=old.origin.y-p.y;
    if(!Number.isFinite(x)||!Number.isFinite(y)) return pairBlocked();
    var detent=localDetents("corner",old.sensitivity).distance;
    var progress=Math.max(0,Math.min(1,Math.min(x,y)/detent));
    var candidate=x>=detent&&y>=detent&&x<=2*y&&y<=2*x?1:0;
    return Object.assign({},old,{progress:progress,candidate:candidate,action:0});
}
// Keep the target outside the entire logical panel, with an inset on both
// sides. Invalid geometry returns an empty target instead of a hit region.
function contactPadGeometry(width,height,panelX,panelWidth,inset,corner) {
    var empty={x:0,y:0,width:0,height:0,left:true,available:false};
    if(![width,height,panelX,panelWidth,inset].every(Number.isFinite)
        ||width<=0||height<=0||panelWidth<=0||panelX<0||panelX+panelWidth>width||inset<0) return empty;
    var left=Math.max(0,panelX-2*inset),right=Math.max(0,width-panelX-panelWidth-2*inset);
    var useLeft=left>=right,space=useLeft?left:right;
    var w=Math.min(corner?96:224,space),h=corner?96:144;
    if(w<(corner?88:168)||height<h+2*inset) return empty;
    var x=corner?(useLeft?inset:width-inset-w)
        :(useLeft?inset+(space-w)/2:panelX+panelWidth+inset+(space-w)/2);
    var y=corner?height-h-inset:Math.max(inset,(height-h)/2);
    return {x:x,y:y,width:w,height:h,left:useLeft,available:true};
}
function commitDirection(distance, velocity, direction, threshold, minimumFlickDistance, flickVelocity) {
    if (!Number.isFinite(distance) || !Number.isFinite(velocity)) return 0;
    const sign = distance < 0 ? -1 : 1;
    if (distance === 0 || (direction !== 0 && sign !== direction)) return 0;
    // Pulling back quickly is an intentional cancellation, even past the detent.
    if (velocity * sign <= -flickVelocity) return 0;
    if (Math.abs(distance) >= threshold) return sign;
    return Math.abs(distance) >= minimumFlickDistance && velocity * sign >= flickVelocity ? sign : 0;
}

// Recorded motion is local to the preview. Interpolate timestamped raw
// translations, not rendered positions, so resistance can be changed on replay.
// The caller bounds recording size and duration; binary search is O(log n).
function recordedTranslation(samples, time) {
    if (!Array.isArray(samples) || !samples.length) return 0;
    if (!Number.isFinite(time) || time <= samples[0].time) return samples[0].distance;
    var last = samples.length - 1;
    if (time >= samples[last].time) return samples[last].distance;
    var low = 0, high = last;
    while (high - low > 1) {
        var mid = (low + high) >> 1;
        if (samples[mid].time <= time) low = mid;
        else high = mid;
    }
    var a = samples[low], b = samples[high];
    var span = b.time - a.time;
    return span <= 0 ? b.distance : a.distance + (b.distance - a.distance) * (time - a.time) / span;
}

// The same velocity filter and pause policy used in the recognizer. A
// recording includes a final held sample, which must not renew its momentum.
function recordedVisualVelocity(samples, smoothing) {
    if (!Array.isArray(samples) || samples.length < 2) return 0;
    var speed = 0, last = samples[0];
    for (var i = 1; i < samples.length; ++i) {
        var next = samples[i];
        if (next.distance === last.distance) continue;
        speed = visualVelocitySample(speed, next.distance - last.distance, next.time - last.time, smoothing);
        last = next;
    }
    return releaseVisualVelocity(speed, samples[samples.length - 1].time - last.time);
}
