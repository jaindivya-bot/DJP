Pull the comments from @divsjain's 15 biggest Instagram reels into one CSV, so they can be mined for hooks, questions and follow-up reel ideas. Read only: never post, reply, like, hide or delete anything on the account.

## The 15 reels (media ID | views | comments | link | opening line)
1. 18034953608754915 | 18.3M | 4,874 | https://www.instagram.com/reel/DT-VWNmje_G/ | Boys don't want much in relationships
2. 17942974140233264 | 12.6M | 1,904 | https://www.instagram.com/reel/DZh-eqONPcO/ | Some things take time before they reach you
3. 17883521706522439 | 8.4M | 6,905 | https://www.instagram.com/reel/DXEoY0cDd5Q/ | Do you know why nice men are single?
4. 18438444307116438 | 5.9M | 2,107 | https://www.instagram.com/reel/DWvWZLqCL1V/ | Finding the right people in your life
5. 18059837069732181 | 5.1M | 1,591 | https://www.instagram.com/reel/Dax0OfQilTR/ | For many men, birthdays change with age
6. 17966501037076489 | 3.5M | 730 | https://www.instagram.com/reel/DYPQKImtH1f/ | The fastest way to lose a good man is not cheating
7. 18036534728810730 | 3.3M | 1,486 | https://www.instagram.com/reel/Dac6WOrAec7/ | Love is not always shown through big promises
8. 18009152114744606 | 3.0M | 1,503 | https://www.instagram.com/reel/Da0W9OHtTRX/ | There is a kind of heartbreak that changes a man
9. 18080876723143471 | 3.0M | 433 | https://www.instagram.com/reel/DYH7RR0CxKz/ | Marrying an entrepreneur is not easy
10. 18096281672119368 | 2.8M | 647 | https://www.instagram.com/reel/DXZNkL8jVrM/ | The most dangerous person in corporate
11. 18595549324052290 | 2.7M | 1,682 | https://www.instagram.com/reel/DZfXnbiSN4O/ | Being nice is not the problem
12. 17849156169665050 | 2.7M | 1,146 | https://www.instagram.com/reel/DTpwTN1jdNo/ | The eldest son listens to everyone
13. 18090228470021502 | 2.4M | 945 | https://www.instagram.com/reel/DUIqyUAjYs3/ | Boys don't ask for much
14. 18372532027086681 | 2.4M | 188 | https://www.instagram.com/reel/DS7d_QAEpwH/ | Your nervous system is relaxed
15. 17883335727623181 | 2.2M | 1,624 | https://www.instagram.com/reel/DeCEAdbBpjW/ | Nice men do not stay single because nobody wants them

## Method A (preferred): Instagram's official Graph API
1. Help me get a short-lived access token from Meta's Graph API Explorer (developers.facebook.com/tools/explorer), logged in as the Facebook account that manages @divsjain, with these permissions: instagram_basic, instagram_manage_comments, pages_show_list, pages_read_engagement. Walk me through it step by step; I will click.
2. I will put the token in an environment variable, IG_TOKEN. Never print it, write it to a file, put it in a script, or commit it.
3. For each media ID, call GET https://graph.facebook.com/v21.0/{media-id}/comments?fields=id,text,timestamp,like_count,replies{text,timestamp,like_count}&limit=50 and follow paging.next until there are no more pages. Wait about 1 second between calls. If a media ID is refused, tell me which and move on.

## Method B (fallback, only if A fails): the browser
Use the browser where I'm logged in to Instagram as @divsjain. Open each reel link, read up to the top 300 comments (Instagram's default order), slowly, like a person scrolling. Stop and tell me if Instagram shows any warning or limit.

## Output
Write DJP Reels Output/comments-top15.csv with these columns:
reel_number, media_id, opening_line, comment_text, like_count, timestamp, is_reply, mentions_count

Privacy: do not save usernames or profile links of commenters. Replace every @handle inside comment_text with @user, and record only how many there were in mentions_count.

Then show me: total comments per reel, how many you saved, and anything you could not get. Do not analyse the comments yourself; I will send the CSV to my other Claude session, which has the full reel data and will do the analysis.
