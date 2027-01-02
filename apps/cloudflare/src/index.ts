// Catalogue snapshots are published offline. All online review mutations use D1 transactions.
import { toSite } from './edgeCopy';
import { body, canonical, integer, literal, single, text } from './input';
export { canonical, compose, literal, single } from './input';
export { recordRanges } from './records';
import { type FormTools } from './forms';
import { formsRoute } from './routes/forms';
import { similarCrops } from './similar';
import { cropParam, movedPathResponse } from './atlas3Crops';
import { isFreshEnv, markFreshEnv } from './atlas3Stamps';
import { drawingFile } from './drawings';
import { composerFile, composerPreflight } from './composer';
import { datasetsRoute } from './datasets';
import { stemmaRoute } from './stemma';
import { styleSpaceRoute } from './styleSpace';
import { typefaceFile } from './typefaces';
import { MAX_BODY, QueryError, addressKey, boundedText, modelFile, modelInfo, query as imageQuery } from './reverse';
import { han2idsModelFile } from './han2idsModels';
import { idsOf, structuresOf, suggest, wordChoices } from './routes/search';
import { structurePage } from './routes/structure';
import { auth, claim, providers, viewer } from './auth';
import { AVATAR_PATH, PICTURE_PATH, avatar, picture, setAvatar, type AvatarExt } from './avatar';
import { RankingError, parseRankingKind, purgeRankingCache, ranking, rankingMe } from './routes/ranking';
import { connections } from './connections';
import { userAwards } from './awards';
import { FreezeError, freezeToday, userDailyTasks } from './dailyTasks';
import { MAX_ROADMAP_LIST, createRoadmapOverride, createRoadmapSubmission, deleteRoadmapOverride, deleteRoadmapSubmission, isRoadmapBot, linkRoadmapCredit, listRoadmapCreditAccounts, listRoadmapOverrides, listRoadmapSubmissions, listUserRoadmapSubmissions, previewRoadmapSubmission, RoadmapSubmissionError, updateRoadmapSubmission } from './roadmapSubmissions';
import { applyOverrideDirectlyToCatalog, createRoadmapEdition, createRoadmapWork, deleteRoadmapEdition, deleteRoadmapWork, listRoadmapCatalog, mergeRoadmapWorks, syncSubmissionCreateToCatalog, syncSubmissionDeleteToCatalog, syncSubmissionUpdateToCatalog, updateRoadmapEdition, updateRoadmapWork } from './roadmapCatalog';
import { listRoadmapVotes, RoadmapVoteError, toggleRoadmapVote } from './roadmapVotes';
import { CollationError, addedPairs, mineAnswers, pairAnswers, saveAnswers } from './collation';
import { userNotifications } from './notifications';
import { timelineRoute } from './timeline';
import { changelogRoute } from './changelog';
import { PreferencesError, getPreferences, markNotificationsSeen, updatePreferences } from './preferences';
import { flagCorpus, flaggedCorpus, reject, reviewerActors, reviewers, submissions } from './routes/admin';
import { historyRoute } from './routes/history';
import { reviewsPage } from './routes/reviews';
import { listingItems } from './atlas3Listing';
import { StaleCrop, staleResponse } from './atlas3Crops';
import { Problem, READ_BUDGET, RETRY_AFTER, StorageUnavailable, described, retried, transient } from './busy';
import { listActiveMerges, reviewRoute } from './routes/review';
import { pageCropsRoute } from './routes/pageCrops';
import { pausedCallback, pausedResponse, pausedSignOut, writes, writesPaused } from './freeze';
import { claimRead, claimWrite, type ClaimTools } from './routes/claims';
import { ComponentFormError, componentForms, setComponentForm } from './componentForms';
import { FavouriteError, favouriteCrops, favouriteIds, setFavourite } from './routes/favourites';
import { MediaIncomplete, mediaResponse } from './atlas3Media';
import { cropRoute } from './routes/crop';
import { booksRoute } from './routes/books';
import { ogRoute } from './routes/og';
import { runsRoute } from './routes/runs';
import { Timing } from './timing';
import { OPEN, opened, openHeaders } from './open';
import { contactPreflight, feedbackCorsHeaders, sendContact } from './contact';
import { communityCounts } from './community';
import { communityPreview } from './preview';
import { bookGallery, cards, characterCard, characterPage, graphemeForms, chronology, citeCharacter, corpusOccurrences, decades, describedIds, occurrences, type CharacterTools } from './routes/character';
import { unencodedForms } from './routes/unencoded';
import { apiV1Route } from './routes/apiV1';
import * as browse from './routes/browse';
import { unknownCounts, unknownListing } from './routes/unknown';
import { layerFilterListing } from './routes/layerFilter';
import { styleQueueListing } from './routes/styleQueue';
export { claimHistoryQuery, currentClaimsQuery, ledgerActionsQuery, ledgerClaimsQuery, resolveClearQuery, resolveWriteQuery } from './ledger';
type Json = Record<string, any>;
const json = (value: unknown, status = 200, headers: HeadersInit = {}) => Response.json(value, {
  status, headers: { 'cache-control': 'no-store', 'x-content-type-options': 'nosniff', ...headers },
});
const cp = (value: string) => [...value].map(c => 'U+' + c.codePointAt(0)!.toString(16).toUpperCase().padStart(4, '0')).join(' ');
const toneMark = (char: string) => [0x302E, 0x302F].includes(char.codePointAt(0)!);
const choseong = (char: string) => {
  const n = char.codePointAt(0)!; return (n >= 0x1100 && n <= 0x115F) || (n >= 0xA960 && n <= 0xA97F);
};
const jungseong = (char: string) => {
  const n = char.codePointAt(0)!; return (n >= 0x1160 && n <= 0x11A7) || (n >= 0xD7B0 && n <= 0xD7C6);
};
const jongseong = (char: string) => {
  const n = char.codePointAt(0)!; return (n >= 0x11A8 && n <= 0x11FF) || (n >= 0xD7CB && n <= 0xD7FF);
};
const FILLERS = [0x115F, 0x1160];
/** An old-Hangul syllable Unicode has no precomposed code point for, checked in NFD so that the NFC
 * spelling 셰 + ᇰ of U+1109 U+1168 U+11F0 is one; text NFC would change has another key. */
export const jamoSyllable = (value: string) => {
  if (!single(value) || [...value].length < 2 || value.normalize('NFC') !== value) return false;
  const chars = [...value.normalize('NFD')]; let i = 0;
  if (chars.every(c => FILLERS.includes(c.codePointAt(0)!))) return false;
  while (i < chars.length && choseong(chars[i])) i++;
  if (!i) return false;
  const vowels = i;
  while (i < chars.length && jungseong(chars[i])) i++;
  if (i === vowels) return false;
  while (i < chars.length && jongseong(chars[i])) i++;
  if (i < chars.length && toneMark(chars[i])) i++;
  return i === chars.length;
};
export const hira = (value: string) => [...literal(value)].map(c => {
  const n = c.codePointAt(0)!; return n >= 0x30a1 && n <= 0x30f6 ? String.fromCodePoint(n - 0x60) : c;
}).join('');
// A character's grapheme family, as a reviewed correction takes it; one the catalogue lacks is its own.
const characterTools: CharacterTools = { literal, jamoSyllable };
const formTools: FormTools = {fail:(status,message,extra)=>{throw new Problem(status,message,extra)},body,text,codePoints:cp};
// What the ledger's routes need of the rest of the Worker (`routes/claims.ts`).
const claimTools: ClaimTools = {fail:(status,message,extra)=>{throw new Problem(status,message,extra)},body,text,canonical:value=>canonical(value),literal,integer};
const routes = {
  async fetch(request:Request,env:Env,ctx:ExecutionContext):Promise<Response>{
    const url=new URL(request.url),path=url.pathname,q=url.searchParams;
    try{
      // Public read-only v1 API: handles its own OPTIONS preflight, rate limits, and API_PAUSED kill switch.
      const v1=await apiV1Route(env,request,url,characterTools,ctx);
      if(v1)return v1;
      if(path.startsWith('/og/v1/')){
        const og=await ogRoute(env,request,url,characterTools,formTools,ctx);
        if(og)return og;
      }
      // Another site asking before it reads the composer's export; this writes nothing, so it is answered under the freeze too.
      if(request.method==='OPTIONS'&&path.startsWith('/atlas/composer/'))return composerPreflight();
      // The write freeze: one check before any route, so no write is reached while it holds.
      if(writesPaused(env)&&writes(request.method,path)){
        if(request.method==='POST'&&path==='/api/auth/sign-out')return pausedSignOut(request,auth(env,url.origin).options);
        if(path.startsWith('/api/auth/callback/'))return pausedCallback(url.origin);
        return pausedResponse(opened(path)?OPEN:{});
      }
      if(path.startsWith('/api/auth/'))return await auth(env,url.origin).handler(request);
      if(request.method==='POST'&&path==='/atlas/similar/query'){
        // An image search writes nothing and needs no session; one address is held to a rate. The
        // body is a vector, never an image, and it is neither stored nor logged.
        const {success}=await env.REVERSE_QUERIES.limit({key:addressKey(request.headers.get('cf-connecting-ip'))});
        if(!success)throw new Problem(429,'Too many image searches at once. Wait a minute and try again.');
        const text=await boundedText(request,MAX_BODY);
        if(text===null)throw new Problem(413,'The search request is too large.');
        let input:Json;try{input=JSON.parse(text)}catch{throw new Problem(400,'The search request is not JSON.')}
        if(!input||typeof input!=='object'||Array.isArray(input))throw new Problem(400,'The search request is not an object.');
        try{return json(await imageQuery(env,input,listingItems,ctx))}
        catch(error){if(error instanceof QueryError)throw new Problem(error.status,error.message,error.extra);throw error}
      }
      // A contact-form / ecosystem feedback message needs no session and writes nothing here (`contact.ts`).
      if(request.method==='OPTIONS'&&path==='/api/contact')return contactPreflight(request);
      if(request.method==='POST'&&path==='/api/contact')return await sendContact(env,request);
      // How many people each chat place has, read from the platforms and kept at the edge (`community.ts`).
      if(request.method==='GET'&&path==='/api/community')return await communityCounts(env,ctx,url);
      // Recent messages from the community's public rooms, for people who have not signed in (`preview.ts`).
      if(request.method==='GET'&&path==='/api/preview')return await communityPreview(env,ctx,url);
      // Roadmap IIIF preview & submission: accepts either a signed-in non-anonymous browser session
      // or a constant-time verified `Authorization: Bearer <ROADMAP_BOT_TOKEN>` (for fish-bot).
      if(request.method==='POST'&&(path==='/api/roadmap/submissions/preview'||path==='/api/roadmap/submissions')){
        const bot=isRoadmapBot(request,env as Env&{ROADMAP_BOT_TOKEN?:string});
        let submitter:string|null=null;
        if(!bot){
          const origin=request.headers.get('origin');
          if(origin&&origin!==url.origin)throw new Problem(403,'Use the roadmap page on this site.');
          const me=await viewer(env,request,true);
          if(!me||me.anonymous)throw new Problem(401,'Sign in to propose a roadmap document.');
          submitter=me.id;
        }
        const {success}=await env.CLAIMS.limit({key:`iiif:${addressKey(request.headers.get('cf-connecting-ip'))}`});
        if(!success)throw new Problem(429,'Too many IIIF requests at once. Wait a minute and try again.');
        try{
          const input=await body(request);
          if(path==='/api/roadmap/submissions/preview'){
            return json(await previewRoadmapSubmission(env,input.url),200,{'cache-control':'private, no-store'});
          }
          const item=await createRoadmapSubmission(env,submitter,input);
          await syncSubmissionCreateToCatalog(env,item);
          return json({item},201,{'cache-control':'private, no-store'});
        }
        catch(error){if(error instanceof RoadmapSubmissionError)throw new Problem(error.status,error.message,error.extra);throw error}
      }
      const roadmapPatchMatch=request.method==='PATCH'?path.match(/^\/api\/roadmap\/submissions\/([^/]+)$/):null;
      const roadmapDeleteSubMatch=request.method==='DELETE'?path.match(/^\/api\/roadmap\/submissions\/([^/]+)$/):null;
      const roadmapOverrideCreate=request.method==='POST'&&path==='/api/roadmap/overrides';
      const roadmapOverrideDeleteMatch=request.method==='DELETE'?path.match(/^\/api\/roadmap\/overrides\/([^/]+)$/):null;
      const roadmapWorkCreate=request.method==='POST'&&path==='/api/roadmap/works';
      const roadmapWorkPatchMatch=request.method==='PATCH'?path.match(/^\/api\/roadmap\/works\/([^/]+)$/):null;
      const roadmapWorkDeleteMatch=request.method==='DELETE'?path.match(/^\/api\/roadmap\/works\/([^/]+)$/):null;
      const roadmapWorkMergeMatch=request.method==='POST'?path.match(/^\/api\/roadmap\/works\/([^/]+)\/merge$/):null;
      const roadmapEditionCreate=request.method==='POST'&&path==='/api/roadmap/editions';
      const roadmapEditionPatchMatch=request.method==='PATCH'?path.match(/^\/api\/roadmap\/editions\/([^/]+)$/):null;
      const roadmapEditionDeleteMatch=request.method==='DELETE'?path.match(/^\/api\/roadmap\/editions\/([^/]+)$/):null;
      if(roadmapPatchMatch||roadmapDeleteSubMatch||roadmapOverrideCreate||roadmapOverrideDeleteMatch||roadmapWorkCreate||roadmapWorkPatchMatch||roadmapWorkDeleteMatch||roadmapWorkMergeMatch||roadmapEditionCreate||roadmapEditionPatchMatch||roadmapEditionDeleteMatch){
        const bot=isRoadmapBot(request,env as Env&{ROADMAP_BOT_TOKEN?:string});
        let actor='bot';
        if(!bot){
          const origin=request.headers.get('origin');
          if(origin&&origin!==url.origin)throw new Problem(403,'Use the roadmap page on this site.');
          const me=await viewer(env,request,true);
          if(!me?.admin)throw new Problem(403,'Only an admin or the roadmap bot can edit roadmap entries.');
          actor=me.name||me.id;
        }
        const {success}=await env.CLAIMS.limit({key:`iiif:${addressKey(request.headers.get('cf-connecting-ip'))}`});
        if(!success)throw new Problem(429,'Too many IIIF requests at once. Wait a minute and try again.');
        try{
          if(roadmapPatchMatch){
            const input=await body(request);
            const item=await updateRoadmapSubmission(env,decodeURIComponent(roadmapPatchMatch[1]),input);
            await syncSubmissionUpdateToCatalog(env,item,input);
            return json({item},200,{'cache-control':'private, no-store'});
          }
          if(roadmapDeleteSubMatch){
            const subId=decodeURIComponent(roadmapDeleteSubMatch[1]);
            const res=await deleteRoadmapSubmission(env,subId);
            await syncSubmissionDeleteToCatalog(env,subId);
            return json(res,200,{'cache-control':'private, no-store'});
          }
          if(roadmapOverrideCreate){
            const input=await body(request);
            const override=await createRoadmapOverride(env,input,actor);
            await applyOverrideDirectlyToCatalog(env,override);
            return json({override},201,{'cache-control':'private, no-store'});
          }
          if(roadmapOverrideDeleteMatch){
            return json(await deleteRoadmapOverride(env,decodeURIComponent(roadmapOverrideDeleteMatch[1])),200,{'cache-control':'private, no-store'});
          }
          if(roadmapWorkCreate){
            return json({work:await createRoadmapWork(env,await body(request))},201,{'cache-control':'private, no-store'});
          }
          if(roadmapWorkPatchMatch){
            return json({work:await updateRoadmapWork(env,decodeURIComponent(roadmapWorkPatchMatch[1]),await body(request))},200,{'cache-control':'private, no-store'});
          }
          if(roadmapWorkDeleteMatch){
            return json(await deleteRoadmapWork(env,decodeURIComponent(roadmapWorkDeleteMatch[1])),200,{'cache-control':'private, no-store'});
          }
          if(roadmapWorkMergeMatch){
            const input=await body(request);
            return json(await mergeRoadmapWorks(env,decodeURIComponent(roadmapWorkMergeMatch[1]),String(input.target_work_id??'')),200,{'cache-control':'private, no-store'});
          }
          if(roadmapEditionCreate){
            return json({edition:await createRoadmapEdition(env,await body(request))},201,{'cache-control':'private, no-store'});
          }
          if(roadmapEditionPatchMatch){
            return json({edition:await updateRoadmapEdition(env,decodeURIComponent(roadmapEditionPatchMatch[1]),await body(request))},200,{'cache-control':'private, no-store'});
          }
          if(roadmapEditionDeleteMatch){
            return json(await deleteRoadmapEdition(env,decodeURIComponent(roadmapEditionDeleteMatch[1])),200,{'cache-control':'private, no-store'});
          }
        }
        catch(error){if(error instanceof RoadmapSubmissionError)throw new Problem(error.status,error.message,error.extra);throw error}
      }
      if(request.method==='POST'){
        // Every write is made by the user the request is signed in as; a browser starts an anonymous
        // session before its first one.
        const me=await viewer(env,request,true);
        if(!me)throw new Problem(401,'Sign in to save.');
        // An admin's page: rejecting what a reviewer saved. Banning and roles are Better Auth's own.
        if(path.startsWith('/api/admin/')&&!me.admin)throw new Problem(403,'Only an admin can do this.');
        if(path==='/api/admin/reject')return json(await reject(env,me.id,await body(request),{text}));
        if(path==='/api/admin/corpus-flags')return json(await flagCorpus(env,me.id,await body(request),{text}));
        if(path==='/api/account/avatar'){
          const origin=request.headers.get('origin');
          if(origin&&origin!==url.origin)throw new Problem(403,'Use the account page on this site.');
          const {status,body:out}=await setAvatar(env,me,q.get('source')??'',request);return json(out,status);
        }
        if(path==='/api/account/preferences'){
          const origin=request.headers.get('origin');
          if(origin&&origin!==url.origin)throw new Problem(403,'Use the account page on this site.');
          if(me.anonymous)throw new Problem(401,'Sign in to save preferences.');
          try{
            const patch=await body(request);
            const updated=await updatePreferences(env,me.id,patch);
            if(Object.hasOwn(patch,'public_ranking')||Object.hasOwn(patch,'public_badges')||Object.hasOwn(patch,'featured_badge'))ctx.waitUntil(purgeRankingCache(url.origin));
            return json(updated,200,{'cache-control':'private, no-store'});
          }
          catch(error){if(error instanceof PreferencesError)throw new Problem(error.status,error.message);throw error}
        }
        if(path==='/api/notifications/seen'){
          const origin=request.headers.get('origin');
          if(origin&&origin!==url.origin)throw new Problem(403,'Use the site to manage notifications.');
          if(me.anonymous)throw new Problem(401,'Sign in to manage notifications.');
          return json({seen_at:await markNotificationsSeen(env,me.id)},200,{'cache-control':'private, no-store'});
        }
        const creditMatch=path.match(/^\/api\/admin\/roadmap-submissions\/([^/]+)\/credit$/);
        if(creditMatch){
          if(!(await viewer(env,request,true))?.admin)throw new Problem(403,'Only an admin can link credits.');
          try{
            const input=await body(request);
            const userId=typeof input.user==='string'?input.user.trim():'';
            if(!userId)throw new Problem(400,'Provide a target user id.');
            return json({item:await linkRoadmapCredit(env,decodeURIComponent(creditMatch[1]),userId)},200,{'cache-control':'private, no-store'});
          }
          catch(error){if(error instanceof RoadmapSubmissionError)throw new Problem(error.status,error.message,error.extra);throw error}
        }
        if(path==='/api/daily-tasks/freeze'){
          const origin=request.headers.get('origin');
          if(origin&&origin!==url.origin)throw new Problem(403,'Use the site to manage daily tasks.');
          if(me.anonymous)throw new Problem(401,'Sign in to use a streak freeze.');
          try{return json(await freezeToday(env,me.id),200,{'cache-control':'private, no-store'})}
          catch(error){if(error instanceof FreezeError)throw new Problem(error.status,error.message);throw error}
        }
        if(path==='/api/favourites'){
          try{return json(await setFavourite(env,me.id,await body(request),ctx))}
          catch(error){if(error instanceof FavouriteError)throw new Problem(error.status,error.message);if(error instanceof StaleCrop)return staleResponse();throw error}
        }
        if(path==='/api/component-forms'){
          const origin=request.headers.get('origin');
          if(origin&&origin!==url.origin)throw new Problem(403,'Use the site to add a form.');
          if(me.anonymous)throw new Problem(401,'Sign in to add a form.');
          const {success}=await env.CLAIMS.limit({key:`component-form:${me.id}`});
          if(!success)throw new Problem(429,'Too many forms at once. Wait a minute and try again.');
          try{return json(await setComponentForm(env,me,await body(request)),200,{'cache-control':'private, no-store'})}
          catch(error){if(error instanceof ComponentFormError)throw new Problem(error.status,error.message);throw error}
        }
        if(path==='/api/roadmap/votes'){
          const origin=request.headers.get('origin');
          if(origin&&origin!==url.origin)throw new Problem(403,'Use the site to vote.');
          const {success}=await env.CLAIMS.limit({key:`vote:${addressKey(request.headers.get('cf-connecting-ip'))}`});
          if(!success)throw new Problem(429,'Too many votes at once. Wait a minute and try again.');
          try{return json(await toggleRoadmapVote(env,me.id,await body(request)),200,{'cache-control':'private, no-store'})}
          catch(error){if(error instanceof RoadmapVoteError)throw new Problem(error.status,error.message);throw error}
        }
        if(path==='/api/collation/answers'){
          // Answers count for the people who gave them, so only an account records one; a reader who
          // has not signed in plays on with the answers kept in the browser.
          const origin=request.headers.get('origin');
          if(origin&&origin!==url.origin)throw new Problem(403,'Use the site to answer.');
          if(me.anonymous)throw new Problem(401,'Sign in to record answers.');
          const {success}=await env.CLAIMS.limit({key:`collation:${me.id}`});
          if(!success)throw new Problem(429,'Too many answers at once. Wait a minute and try again.');
          try{return json(await saveAnswers(env,me.id,await body(request)),200,{'cache-control':'private, no-store'})}
          catch(error){if(error instanceof CollationError)throw new Problem(error.status,error.message);throw error}
        }
        if(path==='/api/account/claim'){const {status,body:out}=await claim(env,me,String((await body(request)).reviewer??''),request.headers.get('cf-connecting-ip'));return json(out,status)}
        const pageCropped=await pageCropsRoute(env,request,path,me.id);
        if(pageCropped)return pageCropped;
        const reviewed=await reviewRoute(env,request,path,me.id);
        if(reviewed)return reviewed;
        const claimed=await claimWrite(env,request,path,me,claimTools,async()=>{
          const {success}=await env.CLAIMS.limit({key:addressKey(request.headers.get('cf-connecting-ip'))});
          if(!success)throw new Problem(429,'Too many claims at once. Wait a minute and try again.')},ctx);
        if(claimed)return claimed instanceof Response?claimed:json(claimed);
        const formed=await formsRoute(env,request,path,q,formTools,ctx,me.id);
        if(formed)return formed instanceof Response?formed:json(formed);
        throw new Problem(404,'Unknown endpoint.');
      }
      if(!['GET','HEAD'].includes(request.method))throw new Problem(405,'Method not allowed.');
      if(path.startsWith('/api/admin/')){
        if(!(await viewer(env,request,true))?.admin)throw new Problem(403,'Only an admin can see this.');
        if(path==='/api/admin/reviewers')return json(await reviewers(env,q));
        if(path==='/api/admin/submissions')return json(await submissions(env,q,await reviewerActors(env,Object.fromEntries(q),{text})));
        throw new Problem(404,'Unknown endpoint.');
      }
      const upload=path.match(AVATAR_PATH);
      if(upload)return await avatar(env,upload[1],upload[2],upload[3] as AvatarExt,ctx);
      const pictured=path.match(PICTURE_PATH);
      if(pictured)return await picture(env,pictured[1]);
      if(path==='/api/account/bootstrap'){
        const me=await viewer(env,request);
        if(!me)return json({favourites:[],preferences:null,standing:null,notifications:null},200,{'cache-control':'private, no-store'});
        const named=!me.anonymous;
        const [favs,prefs,standing,notifications]=await Promise.all([
          favouriteIds(env,me.id),
          named?getPreferences(env,me.id):Promise.resolve(null),
          rankingMe(env,me.id,'all').catch(()=>null),
          named?userNotifications(env,me.id).catch(()=>null):Promise.resolve(null),
        ]);
        return json({
          favourites:favs.ids,
          preferences:prefs,
          standing:prefs&&!prefs.gamification_ui?null:standing,
          notifications,
        },200,{'cache-control':'private, no-store'});
      }
      if(path==='/api/account/connections'){const me=await viewer(env,request,true);if(!me)throw new Problem(401,'Sign in to see your account.');return json(await connections(env,me.id))}
      if(path==='/api/account/preferences'){const me=await viewer(env,request,true);if(!me||me.anonymous)throw new Problem(401,'Sign in to see your preferences.');return json(await getPreferences(env,me.id),200,{'cache-control':'private, no-store'})}
      if(path==='/api/component-forms')return json(await componentForms(env,await viewer(env,request)),200,{'cache-control':'private, no-store'});
      if(path==='/api/favourites'||path==='/api/favourites/crops'){
        // A browser that has never signed in has starred nothing, and reading starts no session.
        const me=await viewer(env,request);
        if(path==='/api/favourites')return json(me?await favouriteIds(env,me.id):{ids:[]},200,{'cache-control':'private, no-store'});
        return json(me?await favouriteCrops(env,me.id,integer(q,'offset',0),integer(q,'limit',60,60),listingItems):{items:[],total:0,offset:0,next:null},200,{'cache-control':'private, no-store'});
      }
      if(path==='/api/account')return json({user:await viewer(env,request,true),providers:providers(env)});
      if(path==='/health')return json(await browse.health(env));
      const image=path.match(/^\/atlas\/media\/([a-f0-9]{64})\.webp$/);
      if(image){
        try{const found=await mediaResponse(env,request,image[1],ctx);if(found)return found}
        catch(error){if(error instanceof MediaIncomplete)throw new Problem(503,'Image publication is incomplete.');throw error}
        throw new Problem(404,'Image not found.');
      }
      // A round leaves out what its reviewer skipped lately, so it reads who is asking.
      if(path==='/atlas'){const timing=new Timing();const body=await browse.catalogue(env,ctx,url,q.get('purpose')==='review'?(await viewer(env,request))?.id??null:null,timing);
        return json(body,200,{'server-timing':timing.header()})}
      if(path==='/atlas/unknown/counts')return json(await unknownCounts(env,ctx,url.origin,url),200,{'cache-control':'public, max-age=30, stale-while-revalidate=60'});
      if(path==='/atlas/unknown')return json(await unknownListing(env,ctx,url));
      if(path==='/atlas/filter')return json(await layerFilterListing(env,ctx,url));
      if(path==='/atlas/style-queue')return json(await styleQueueListing(env,ctx,url));
      if(path==='/api/ranking'){
        try{return await ranking(env,url,ctx)}
        catch(error){if(error instanceof RankingError)throw new Problem(error.status,error.message);throw error}
      }
      if(path==='/api/ranking/me'){
        const me=await viewer(env,request);
        if(!me)return json({standing:null},200,{'cache-control':'private, no-store'});
        try{return json({standing:await rankingMe(env,me.id,parseRankingKind(q.get('kind')))},200,{'cache-control':'private, no-store'})}
        catch(error){if(error instanceof RankingError)throw new Problem(error.status,error.message);throw error}
      }
      if(path==='/api/awards/me'){
        const me=await viewer(env,request);
        if(!me)return json({items:[],launch_at:null},200,{'cache-control':'private, no-store'});
        return json(await userAwards(env,me.id),200,{'cache-control':'private, no-store'});
      }
      if(path==='/api/notifications'){
        const me=await viewer(env,request);
        if(!me)return json({items:[],unread:0,seen_at:null,muted:false},200,{'cache-control':'private, no-store'});
        return json(await userNotifications(env,me.id),200,{'cache-control':'private, no-store'});
      }
      if(path==='/api/daily-tasks'){
        const me=await viewer(env,request);
        if(!me)return json({enabled:false,timezone:'UTC',today:'',tasks:[],active_days_30d:0,active_days_week:0,current_run:0},200,{'cache-control':'private, no-store'});
        return json(await userDailyTasks(env,me.id),200,{'cache-control':'private, no-store'});
      }
      if(path==='/api/roadmap'){
        return json(await listRoadmapCatalog(env),200,{'cache-control':'no-cache'});
      }
      if(path==='/api/roadmap/submissions'){
        const [items, accounts, overrides] = await Promise.all([
          listRoadmapSubmissions(env, integer(q, 'limit', MAX_ROADMAP_LIST, MAX_ROADMAP_LIST)),
          listRoadmapCreditAccounts(env),
          listRoadmapOverrides(env),
        ]);
        return json({ items, accounts, overrides }, 200, { 'cache-control': 'no-cache' });
      }
      if(path==='/api/roadmap/submissions/mine'){
        const me=await viewer(env,request);
        if(!me||me.anonymous)return json({items:[]},200,{'cache-control':'private, no-store'});
        return json({items:await listUserRoadmapSubmissions(env,me.id,integer(q,'limit',50,200))},200,{'cache-control':'private, no-store'});
      }
      if(path==='/api/roadmap/votes'){
        const me=await viewer(env,request);
        return json(await listRoadmapVotes(env,me?.id??null),200,{'cache-control':'private, no-store'});
      }
      if(path==='/api/collation/pair'){
        const me=await viewer(env,request);
        try{return json(await pairAnswers(env,q.get('pair'),me&&!me.anonymous?me.id:null,q.get('work')),200,{'cache-control':'private, no-store'})}
        catch(error){if(error instanceof CollationError)throw new Problem(error.status,error.message);throw error}
      }
      if(path==='/api/collation/mine'){
        const me=await viewer(env,request);
        if(!me||me.anonymous)return json({answers:[]},200,{'cache-control':'private, no-store'});
        try{return json(await mineAnswers(env,me.id,q.get('work')),200,{'cache-control':'private, no-store'})}
        catch(error){if(error instanceof CollationError)throw new Problem(error.status,error.message);throw error}
      }
      if(path==='/api/collation/added'){
        try{return json(await addedPairs(env,q.get('work')),200,{'cache-control':'public, max-age=60'})}
        catch(error){if(error instanceof CollationError)throw new Problem(error.status,error.message);throw error}
      }
      if(path==='/api/timeline')return await timelineRoute(env,url,ctx);
      if(path==='/api/changelog')return await changelogRoute(env,url,ctx);
      if(path==='/atlas/history')return await historyRoute(env,url,(await viewer(env,request))?.id??null,{text,integer},ctx);
      const run=await runsRoute(env,ctx,url);
      if(run)return run;
      if(path==='/atlas/graphemes/counts'){
        const {text:counts,tag}=await browse.graphemeCounts(env,ctx,url),headers={'cache-control':'private, no-cache',etag:tag};
        if(request.headers.get('if-none-match')===tag)return new Response(null,{status:304,headers});
        return new Response(counts,{headers:{'content-type':'application/json','x-content-type-options':'nosniff',...headers}});
      }
      const cropped=await cropRoute(env,ctx,url);
      if(cropped)return cropped;
      const books=await booksRoute(env,url,ctx);
      if(books)return books;
      const PUBLIC_CACHE={'cache-control':'public, max-age=60, s-maxage=300, stale-while-revalidate=600'};
      if(path==='/api/unencoded')return json(await unencodedForms(env,q,ctx),200,PUBLIC_CACHE);
      if(path==='/atlas/collection/status')return json(await browse.siteValue(env,'collection'),200,PUBLIC_CACHE);
      if(path==='/atlas/dates/stats')return json(await browse.dateStats(env,ctx,url),200,PUBLIC_CACHE);
      if(path==='/atlas/groups/stats')return json(await browse.groupStats(env,ctx,url),200,PUBLIC_CACHE);
      const read=await claimRead(env,url,claimTools,ctx);
      if(read)return read instanceof Response?read:json(read);
      if(path==='/atlas/reviews'||path==='/atlas/reviews.json')return json(await reviewsPage(env,q),200,
        path.endsWith('.json')?{'content-disposition':'attachment; filename="atlas-character-reviews.json"'}:{});
      if(path==='/atlas/merges'||path==='/atlas/merges.json')return json(await listActiveMerges(env,q),200,
        path.endsWith('.json')?{'content-disposition':'attachment; filename="atlas-crop-merges.json"'}:{});
      const cited=path.match(/^\/atlas\/cite\/([^/]+)\/([^/]+)$/);
      if(cited&&(cited[1]==='grapheme'||cited[1]==='form'))return await citeCharacter(env,ctx,url,cited[1],cited[2],characterTools,OPEN);
      if(path==='/atlas/similar/model')return json(await modelInfo(env));
      if(path.startsWith('/atlas/ids/')){
        const drawing=await drawingFile(env,path.slice('/atlas/ids/'.length),request,ctx);
        if(!drawing)throw new Problem(404,'No drawing of this sequence.');
        return drawing;
      }
      if(path.startsWith('/atlas/composer/')){
        const file=await composerFile(env,path.slice('/atlas/composer/'.length),request,ctx);
        if(!file)throw new Problem(404,'No such composer file.');
        return file;
      }
      const dataset=await datasetsRoute(env,request,path,ctx);
      if(dataset)return dataset;
      const stemma=await stemmaRoute(env,request,path);
      if(stemma)return stemma;
      const styleSpace=await styleSpaceRoute(env,request,path,ctx);
      if(styleSpace)return styleSpace;
      if(path.startsWith('/atlas/fonts/')){
        const file=await typefaceFile(env,path.slice('/atlas/fonts/'.length),request,ctx);
        if(!file)throw new Problem(404,'No such font file.');
        return file;
      }
      if(path.startsWith('/atlas/similar/files/')){
        const file=await modelFile(env,path.slice('/atlas/similar/files/'.length),request,ctx);
        if(!file)throw new Problem(404,'No such model file.');
        return file;
      }
      if(path.startsWith('/atlas/han2ids/models/')){
        const file=await han2idsModelFile(path.slice('/atlas/han2ids/models/'.length),request,ctx);
        if(!file)throw new Problem(404,'No such han2ids model file.');
        return file;
      }
      const similar=path.match(/^\/atlas\/characters\/([^/]+)\/similar$/);
      if(similar){const named=await cropParam(env,similar[1],ctx);
        if(named&&'moved' in named)return movedPathResponse(url,similar[1],named.moved);
        const crop=named&&('id' in named?named.id:named.retired);
        return json(await similarCrops(env,crop,integer(q,'limit',12,20),listingItems,ctx))}

      if(path==='/layers/word-choices')return json({items:await wordChoices(env,text(q.get('q')??'',128,'reading')??'',[...(q.get('c')??'')].slice(0,4))});
      if(path==='/layers/suggest')return json(await suggest(env,q,ctx));
      if(path==='/layers/ids')return json(await idsOf(env,ctx,url.origin,q.get('c')||''),200,PUBLIC_CACHE);
      if(path==='/layers/structures')return json(await structuresOf(env,ctx,url.origin,q.get('c')||'',q.get('of')||'',q.get('grapheme')||'',q.get('derived')==='1'));
      const structureMatch=path.match(/^\/layers\/structures\/([^/]+)$/);
      if(structureMatch)return json(await structurePage(env,ctx,url,decodeURIComponent(structureMatch[1]),q.get('grapheme')||null,characterTools));
      if(path==='/layers/search'){const found=await suggest(env,q,ctx);return json({...found,results:found.items,match:found.items[0]||null})}
      const layer=path.match(/^\/layers\/characters\/([^/]+)$/);
      if(layer)return json(await characterPage(env,ctx,url,decodeURIComponent(layer[1]),characterTools));
      if(path==='/layers/occurrences')return json(await occurrences(env,await characterCard(env,q.get('code_point')||'',characterTools,ctx),q,ctx));
      if(path==='/layers/candidates'){const found=await corpusOccurrences(env,await characterCard(env,q.get('code_point')||'',characterTools,ctx),q,ctx);
        return json({...found,glyphs:found.total,glyph_items:found.items,retry:false})}
      if(path==='/layers/gallery'){const timing=new Timing();const body=await browse.gallery(env,ctx,q,timing);return json(body,200,{'server-timing':timing.header()})}
      const publicOrFresh = isFreshEnv(env) ? {} : PUBLIC_CACHE;
      if(path==='/layers/decades')return json(await decades(env,ctx,url,characterTools),200,publicOrFresh);
      if(path==='/layers/books')return json(await bookGallery(env,ctx,url,characterTools));
      if(path==='/layers/chronology')return json(await chronology(env,ctx,url,characterTools),200,publicOrFresh);
      if(path==='/layers/summary')return json(await browse.siteValue(env,'corpus_index'),200,PUBLIC_CACHE);
      const formed=path.match(/^\/layers\/graphemes\/([^/]+)\/forms$/);
      if(formed)return json(await graphemeForms(env,ctx,url,decodeURIComponent(formed[1]),characterTools));
      if(path==='/layers/graphemes'||path==='/layers/ligatures')return json(await cards(env,path.endsWith('ligatures')?'ligatures':'graphemes',q,ctx));
      if(path==='/layers/described')return json(await describedIds(env,q));
      if(path==='/atlas/corpus/reviews')return json(await flaggedCorpus(env,listingItems));
      if(path.startsWith('/atlas/forms/')){const formed=await formsRoute(env,request,path,q,formTools,ctx);
        if(formed)return formed instanceof Response?formed:json(formed)}
      throw new Problem(404,'Unknown endpoint.');
    }catch(error){
      const open=openHeaders(path);
      if(error instanceof StorageUnavailable)console.error(JSON.stringify({event:'storage_unavailable',path,where:error.where,...described(error.cause)}));
      if(error instanceof Problem){
        const cors=path==='/api/contact'?feedbackCorsHeaders(request):{};
        const headers=error.extra.code==='busy'?{...open,...cors,'retry-after':String(RETRY_AFTER)}:{...open,...cors};
        if(request.method==='HEAD')return new Response(null,{status:error.status,headers:{'content-type':'application/json',...headers}});
        return json({detail:error.message,...error.extra},error.status,headers);
      }
      throw error;
    }
  },
};

// A writer reads the catalogue as it now stands: a write that succeeds marks the browser for as long as
// another visitor's answers may stand behind it, `CATALOGUE_LAG` seconds of stamps an isolate holds and
// the minute a kept listing stands for (`browse.KEPT_SECONDS`), and a marked request reads the stamps
// afresh, which the isolate then keeps.
const WROTE = 'atlas-wrote';
export const wroteLately = (cookie: string | null) => (cookie ?? '').split(';').some(part => part.trim() === `${WROTE}=1`);
export function markWriter(response: Response, lag: number, kept = 0): Response {
  if (!(lag > 0) || !response.ok) return response;
  const marked = new Response(response.body, response);
  marked.headers.append('set-cookie', `${WROTE}=1; Max-Age=${lag + kept}; Path=/; HttpOnly; Secure; SameSite=Lax`);
  return marked;
}
export default {
  async fetch(request:Request,env:Env,ctx:ExecutionContext):Promise<Response>{
    // A read is tried again while D1 is busy; a write is answered at once, and the browser keeps it
    // until the database is back.
    const read=request.method==='GET'||request.method==='HEAD';
    const isPublicApi=new URL(request.url).pathname.startsWith('/api/v1/');
    const scoped=!isPublicApi&&wroteLately(request.headers.get('cookie'))?markFreshEnv({...env,CATALOGUE_LAG:'0' as string} as Env):env;
    const outcome=await retried(()=>routes.fetch(request,scoped,ctx),read?READ_BUDGET:0);
    if('value' in outcome)return read||isPublicApi?toSite(outcome.value):markWriter(outcome.value,Number(env.CATALOGUE_LAG),browse.KEPT_SECONDS);
    const path=new URL(request.url).pathname,open=openHeaders(path);
    const busy=transient(outcome.error);
    console.error(JSON.stringify({event:'request_failed',path,method:request.method,busy,attempts:outcome.attempts,...described(outcome.error)}));
    if(busy){
      const headers={...open,'retry-after':String(RETRY_AFTER)};
      if(request.method==='HEAD')return new Response(null,{status:503,headers:{'content-type':'application/json',...headers}});
      return json({detail:'The database is updating. Try again in a moment.',code:'busy'},503,headers);
    }
    if(request.method==='HEAD')return new Response(null,{status:500,headers:{'content-type':'application/json',...open}});
    return json({detail:'The request could not be completed.',code:'failed'},500,open);
  },
} satisfies ExportedHandler<Env>;
